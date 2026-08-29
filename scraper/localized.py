"""다국어 상품명 병합과 보존.

**어댑터는 지금 매장에서 읽은 것만 돌려준다.** 이전 저장본을 읽어 합치는
책임은 여기에 있다. 섞으면 수집기가 저장 형식을 알아야 하고, 실패했을 때
무엇을 지켜야 하는지가 어댑터마다 갈린다.

가장 중요한 계약은 **fail-soft** 다. 한국어 경로가 하루 흔들렸다고 어제까지
보이던 이름 2,500개가 통째로 영어로 돌아가면 안 된다. 그래서 "0건 수신" 을
"번역이 없다" 로 읽지 않는다.

성공처럼 보이는 실패도 잡는다. HTTP 200 과 0건만 보면 첫 페이지가 반복되거나
로그인 화면을 상품으로 파싱한 경우를 통과시킨다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Sequence

from scraper.models import Product

#: 이전 확보량 대비 이 비율 아래로 떨어지면 부분 실패로 본다. 매장이 실제로
#: 상품을 줄인 날과 구분되지 않지만, 잘못 지키는 쪽이 잘못 지우는 쪽보다 싸다.
SUSPICIOUS_DROP_RATIO = 0.5

COMPLETE = "complete"
PARTIAL = "partial"
FAILED = "failed"


@dataclass
class LocalizedFetch:
    """한 언어의 수집 결과. 어댑터가 돌려주는 형태다."""

    names: Dict[str, str] = field(default_factory=dict)
    variant_names: Dict[str, str] = field(default_factory=dict)
    #: 어댑터가 스스로 감지한 이상. 비어 있어야 정상이다.
    failures: List[str] = field(default_factory=list)
    pages: int = 0


@dataclass
class LocaleStatus:
    """매장 meta 에 기록할 언어별 상태.

    이미지 manifest 의 어휘를 재사용하지 않는다. 이미지와 상품명은 수명주기도
    실패의 의미도 다르다. 같은 필드명을 쓰면 한쪽 기준으로 다른 쪽을 읽는다.
    """

    status: str
    canonical_count: int = 0
    matched_count: int = 0
    retained_count: int = 0
    missing_count: int = 0
    localized_only_count: int = 0
    hangul_ratio: Optional[float] = None
    last_attempt_at: Optional[str] = None
    last_success_at: Optional[str] = None
    last_error: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "status": self.status,
            "canonical_count": self.canonical_count,
            "matched_count": self.matched_count,
            "retained_count": self.retained_count,
            "missing_count": self.missing_count,
            "localized_only_count": self.localized_only_count,
            "hangul_ratio": self.hangul_ratio,
            "last_attempt_at": self.last_attempt_at,
            "last_success_at": self.last_success_at,
            "last_error": self.last_error,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def detect_failures(
    fetch: LocalizedFetch, previous: Optional[LocaleStatus], max_pages: int
) -> List[str]:
    """성공처럼 보이는 실패를 찾는다.

    한국어 응답이 영어와 같다는 것은 실패가 아니다. 브랜드명처럼 매장이
    번역하지 않은 상품이 실제로 있다. 한글 포함 여부를 통과 조건으로 쓰면
    정상적인 미번역 상품 때문에 매일 실패로 뜬다.
    """
    problems = list(fetch.failures)
    if not fetch.names:
        problems.append("localized_names_empty")
    if max_pages and fetch.pages >= max_pages:
        problems.append("localized_max_pages_reached")
    if previous is not None and previous.matched_count:
        ratio = len(fetch.names) / previous.matched_count
        if ratio < SUSPICIOUS_DROP_RATIO:
            problems.append(
                f"localized_count_dropped {len(fetch.names)} < {previous.matched_count}"
            )
    return problems


def _hangul_ratio(values: Iterable[str]) -> Optional[float]:
    values = list(values)
    if not values:
        return None
    hits = sum(1 for v in values if any("가" <= ch <= "힣" for ch in v))
    return round(hits / len(values), 4)


def merge_localized(
    products: Sequence[Product],
    locale: str,
    fetch: Optional[LocalizedFetch],
    previous_by_id: Dict[str, Dict[str, str]],
    previous_variant_by_id: Dict[str, Dict[str, str]],
    previous_status: Optional[LocaleStatus] = None,
    max_pages: int = 0,
    error: Optional[str] = None,
) -> tuple[List[Product], LocaleStatus]:
    """현지화 이름을 상품에 붙이고 상태를 만든다.

    `products` 가 정본이다. 여기에 없는 ID 는 상품으로 추가하지 않는다.
    캐논에서 사라진 상품의 번역은 함께 사라진다 — 이전 값을 키로 들고 다니지
    않으므로 자연히 그렇게 된다.
    """
    attempted = _now()
    canonical = len(products)

    if fetch is None:
        status = LocaleStatus(
            status=FAILED,
            canonical_count=canonical,
            last_attempt_at=attempted,
            last_success_at=previous_status.last_success_at if previous_status else None,
            last_error=error or "localized_fetch_missing",
        )
        merged = _apply(products, locale, {}, {}, previous_by_id, previous_variant_by_id)
        status.retained_count = _count_with_locale(merged, locale)
        return merged, status

    problems = detect_failures(fetch, previous_status, max_pages)
    fatal = not fetch.names or any(
        p.startswith(("localized_names_empty", "localized_count_dropped")) for p in problems
    )

    names = {} if fatal else fetch.names
    variant_names = {} if fatal else fetch.variant_names
    merged = _apply(products, locale, names, variant_names, previous_by_id, previous_variant_by_id)

    canonical_ids = {p.source_product_id for p in products}
    matched = sum(1 for p in products if p.source_product_id in names)
    retained = _count_with_locale(merged, locale) - matched
    status = LocaleStatus(
        status=FAILED if fatal else (COMPLETE if matched == canonical else PARTIAL),
        canonical_count=canonical,
        matched_count=matched,
        retained_count=max(retained, 0),
        missing_count=canonical - matched,
        localized_only_count=len(set(fetch.names) - canonical_ids),
        hangul_ratio=_hangul_ratio(fetch.names.values()),
        last_attempt_at=attempted,
        last_success_at=(
            attempted if not fatal else (previous_status.last_success_at if previous_status else None)
        ),
        last_error="; ".join(problems) or None,
    )
    return merged, status


def _apply(
    products: Sequence[Product],
    locale: str,
    names: Dict[str, str],
    variant_names: Dict[str, str],
    previous_by_id: Dict[str, Dict[str, str]],
    previous_variant_by_id: Dict[str, Dict[str, str]],
) -> List[Product]:
    out: List[Product] = []
    for product in products:
        name = names.get(product.source_product_id)
        if name is None:
            # 이번에 못 받았다. 이전 값이 있으면 지킨다. 다만 같은 ID 가
            # 다른 상품에 재사용됐을 수 있으므로 URL 이 그대로일 때만이다.
            name = _retained(previous_by_id, product.source_product_id, locale, product.url)
        variant = None
        if product.source_variant_id:
            variant = variant_names.get(product.source_variant_id)
            if variant is None:
                variant = _retained(
                    previous_variant_by_id, product.source_variant_id, locale, product.url
                )

        localized = dict(product.localized_names or {})
        if name and name != product.name_clean:
            localized[locale] = name
        else:
            localized.pop(locale, None)

        localized_variant = dict(product.localized_variant_names or {})
        if variant and variant != (product.variant_name or ""):
            localized_variant[locale] = variant
        else:
            localized_variant.pop(locale, None)

        out.append(replace(
            product,
            localized_names=localized or None,
            localized_variant_names=localized_variant or None,
        ))
    return out


def _retained(
    store: Dict[str, Dict[str, str]], key: str, locale: str, url: str
) -> Optional[str]:
    """이전 이름을 물려줄지 판단한다. URL 이 바뀌었으면 물려주지 않는다."""
    entry = store.get(key)
    if not entry:
        return None
    if entry.get("__url__") not in (None, url):
        return None
    return entry.get(locale)


def _count_with_locale(products: Sequence[Product], locale: str) -> int:
    return sum(1 for p in products if (p.localized_names or {}).get(locale))


def previous_maps(stored_products: Iterable[Dict[str, object]]) -> tuple[
    Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]
]:
    """저장된 JSON 에서 이전 현지화 이름을 뽑는다.

    같은 상품 ID 가 다른 상품에 재사용되는 경우를 대비해 URL 도 함께 본다.
    URL 이 바뀌었으면 이전 이름을 물려주지 않는다.
    """
    by_id: Dict[str, Dict[str, str]] = {}
    by_variant: Dict[str, Dict[str, str]] = {}
    for row in stored_products:
        url = row.get("url")
        names = row.get("localized_names")
        if isinstance(names, dict) and names:
            entry = {str(k): str(v) for k, v in names.items()}
            if isinstance(url, str):
                entry["__url__"] = url
            by_id[str(row.get("source_product_id"))] = entry
        variant_names = row.get("localized_variant_names")
        variant_id = row.get("source_variant_id")
        if isinstance(variant_names, dict) and variant_names and variant_id:
            entry = {str(k): str(v) for k, v in variant_names.items()}
            if isinstance(url, str):
                entry["__url__"] = url
            by_variant[str(variant_id)] = entry
    return by_id, by_variant
