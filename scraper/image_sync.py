"""일일 상품 수집 뒤 신규·변경 이미지만 R2와 동기화한다.

선택 기준은 로컬 파일이 아니라 ``data/image-manifest.json`` 이다.
GitHub Actions에는 초기 미러링 때 쓴 ``public/images``가 없기 때문이다.

이번 경로가 하는 일은 세 가지뿐이다.

* manifest에 없는 현재 상품을 안전하게 받아 pending → active로 공개
* 정규화한 원본 주소가 바뀐 active 상품을 새 객체 확인 뒤 교체
* 성공한 **이번 수집**의 상품 목록으로만 stale/복귀 상태를 조정

주간 조건부 전수 점검과 30일 GC는 별도 작업이다. 일일 경로에 섞으면 첫 실행에
5천 장을 다시 받아 가격 수집 시간을 예측하기 어려워진다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Protocol

from scraper import image_manifest as im
from scraper import image_runner
from scraper.image_fetch import FetchedImage, ImageFetcher, ImageRejected, normalize_source_key
from scraper.image_runner import ObjectStore, PublishResult


class Fetcher(Protocol):
    def fetch(
        self,
        url: str,
        *,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
    ) -> Optional[FetchedImage]: ...


@dataclass(frozen=True)
class Candidate:
    rid: str
    source_url: str
    source_key: str
    kind: str  # new | pending | changed


@dataclass
class SyncResult:
    shop: str
    candidates: int = 0
    fetched_objects: int = 0
    uploaded: int = 0
    replaced: int = 0
    unchanged: int = 0
    failed: int = 0
    skipped_disabled: int = 0
    skipped_blocked: int = 0
    head_failed: int = 0
    conflicts: int = 0
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.head_failed == 0 and self.conflicts == 0


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def product_rid(shop: str, product: Dict[str, Any]) -> str:
    variant = product.get("source_variant_id") or "_"
    return f"{shop}:{product.get('source_product_id')}:{variant}"


def products_for(data_root: Path, shop: str) -> List[Dict[str, Any]]:
    payload = _read_json(data_root / "shops" / f"{shop}.json", {})
    return payload.get("products", [])


def successful_collection_shops(
    data_root: Path, selected: Optional[Iterable[str]] = None
) -> List[str]:
    """이번 수집에서 성공한 매장만 돌려준다.

    실패한 매장은 이전 정상 JSON을 유지한다. 그 파일을 현재 상품 목록으로 읽어
    reconcile하면 오늘 사라진 상품을 알 수 없고, 낡은 사진 상태를 새 관측처럼
    기록하게 된다. 수집 manifest의 세 시각/상태를 함께 확인해 막는다.
    """
    payload = _read_json(data_root / "manifest.json", {})
    generated_at = payload.get("generated_at")
    allowed = set(selected) if selected is not None else None
    result = []
    for shop, meta in sorted(payload.get("shops", {}).items()):
        if allowed is not None and shop not in allowed:
            continue
        if (
            generated_at
            and meta.get("status") == "fresh"
            and meta.get("last_attempt_at") == generated_at
            and meta.get("last_success_at") == generated_at
        ):
            result.append(shop)
    return result


def plan_shop(manifest: Dict[str, Any], shop: str, products: Iterable[Dict[str, Any]]) -> List[Candidate]:
    candidates: List[Candidate] = []
    for product in products:
        source_url = product.get("source_image_url")
        if not source_url:
            continue
        rid = product_rid(shop, product)
        source_key = normalize_source_key(source_url)
        item = manifest.get("items", {}).get(rid)
        if item and item.get("publication_status") == im.DISABLED:
            continue
        if item is None:
            kind = "new"
        elif item.get("publication_status") == im.PENDING:
            kind = "pending"
        elif item.get("source_key") != source_key:
            kind = "changed"
        else:
            continue
        candidates.append(Candidate(rid, source_url, source_key, kind))
    return sorted(candidates, key=lambda row: row.rid)


def _save_reconciliation(path: Path, shop: str, present_rids: Iterable[str]) -> None:
    manifest, token = im.load(path)
    im.record_shop_attempt(manifest, shop)
    im.reconcile(manifest, shop, present_rids)
    im.save(path, manifest, expected=token)


def _record_pending(path: Path, candidate: Candidate, shop: str, fetched: FetchedImage) -> str:
    """pending을 저장하고 저장 뒤 실제 상태를 돌려준다."""
    manifest, token = im.load(path)
    existing = manifest["items"].get(candidate.rid)
    if existing and existing.get("publication_status") == im.ACTIVE:
        return im.ACTIVE
    im.record_pending(
        manifest,
        candidate.rid,
        shop=shop,
        source_key=fetched.normalized_source_key,
        content_hash=fetched.content_hash,
        width=fetched.width,
        height=fetched.height,
        etag=fetched.etag,
        last_modified=fetched.last_modified,
    )
    im.save(path, manifest, expected=token)
    latest, _ = im.load(path)
    return latest["items"].get(candidate.rid, {}).get("publication_status", "missing")


def _record_error(path: Path, rids: Iterable[str], reason: str) -> None:
    manifest, token = im.load(path)
    for rid in rids:
        im.record_fetch_error(manifest, rid, reason)
    im.save(path, manifest, expected=token)


def _finish_shop(path: Path, shop: str, result: SyncResult) -> None:
    manifest, token = im.load(path)
    if result.ok:
        im.record_shop_success(manifest, shop)
    else:
        im.record_shop_error(
            manifest,
            shop,
            f"{result.failed} fetch/upload errors; {result.head_failed} HEAD failures; "
            f"{result.conflicts} conflicts",
        )
    im.save(path, manifest, expected=token)


def _add_publish_result(target: SyncResult, outcome: PublishResult) -> None:
    target.uploaded += outcome.uploaded
    target.replaced += outcome.replaced
    target.unchanged += outcome.unchanged
    target.skipped_disabled += outcome.skipped_disabled
    target.skipped_blocked += outcome.skipped_blocked
    target.head_failed += outcome.head_failed
    target.conflicts += outcome.conflicts
    target.notes.extend(outcome.notes)


def sync_shop(
    data_root: Path,
    shop: str,
    fetcher: Fetcher,
    store: ObjectStore,
) -> SyncResult:
    manifest_path = data_root / "image-manifest.json"
    products = products_for(data_root, shop)
    present_rids = [product_rid(shop, product) for product in products]
    _save_reconciliation(manifest_path, shop, present_rids)

    manifest, _ = im.load(manifest_path)
    candidates = plan_shop(manifest, shop, products)
    result = SyncResult(shop=shop, candidates=len(candidates))

    # Shopify variant처럼 같은 원본을 여러 rid가 공유하는 경우 한 번만 받는다.
    groups: Dict[str, List[Candidate]] = {}
    for candidate in candidates:
        groups.setdefault(candidate.source_key, []).append(candidate)

    for group in groups.values():
        first = group[0]
        try:
            fetched = fetcher.fetch(first.source_url)
            if fetched is None:
                raise ImageRejected("unexpected_304", first.source_url)
            result.fetched_objects += 1
        except Exception as error:  # 한 원본의 예상 밖 오류도 다른 상품을 막지 않는다.
            if isinstance(error, ImageRejected):
                reason = f"{error.reason}: {error.detail}" if error.detail else error.reason
            else:
                reason = f"{type(error).__name__}: {error}"
            _record_error(manifest_path, (row.rid for row in group), reason)
            result.failed += len(group)
            result.notes.append(f"{first.source_key}: {reason}")
            continue

        for candidate in group:
            try:
                manifest, _ = im.load(manifest_path)
                item = manifest["items"].get(candidate.rid)
                status = item.get("publication_status") if item else None
                outcome = PublishResult()
                if status in (None, im.PENDING):
                    status = _record_pending(manifest_path, candidate, shop, fetched)
                    if status == im.PENDING:
                        image_runner.publish_shop(
                            manifest_path,
                            shop,
                            store,
                            lambda _key, body=fetched.converted: body,
                            result=outcome,
                            rids=[candidate.rid],
                        )
                    elif status == im.ACTIVE:
                        image_runner.replace_active(
                            manifest_path,
                            candidate.rid,
                            shop=shop,
                            source_key=fetched.normalized_source_key,
                            content_hash=fetched.content_hash,
                            width=fetched.width,
                            height=fetched.height,
                            body=fetched.converted,
                            etag=fetched.etag,
                            last_modified=fetched.last_modified,
                            store=store,
                            result=outcome,
                        )
                elif status == im.ACTIVE:
                    image_runner.replace_active(
                        manifest_path,
                        candidate.rid,
                        shop=shop,
                        source_key=fetched.normalized_source_key,
                        content_hash=fetched.content_hash,
                        width=fetched.width,
                        height=fetched.height,
                        body=fetched.converted,
                        etag=fetched.etag,
                        last_modified=fetched.last_modified,
                        store=store,
                        result=outcome,
                    )
                _add_publish_result(result, outcome)
            except Exception as error:  # 한 사진 실패가 다른 상품과 가격 배포를 막지 않는다.
                reason = f"{type(error).__name__}: {error}"
                _record_error(manifest_path, [candidate.rid], reason)
                result.failed += 1
                result.notes.append(f"{candidate.rid}: {reason}")

    _finish_shop(manifest_path, shop, result)
    return result


def default_fetcher() -> ImageFetcher:
    return ImageFetcher()
