"""로컬 이미지를 R2 로 올리고 manifest 를 갱신하는 실행기.

`image_fetch`(안전 다운로더)와 `image_manifest`(상태·차단)를 잇는 자리다.
여기가 **순서를 지키는 곳**이다. 순서가 계약의 절반이다.

    object_key 계산
    → is_blocked 확인          ← 업로드 전에. 뒤에서 막으면 객체는 이미 R2 에 있다
    → R2 업로드
    → 원격 HEAD 로 존재 확인
    → pending → active
    → manifest 저장 (CAS)

`record_replacement` 의 차단 검사는 계약상 업로드 **다음**에 돈다. 그것만으로는
manifest 만 막고 **객체는 되살아난다.** 삭제 요청의 목적이 무산된다.
그래서 업로드 전 검사와 저장 시 CAS 가 **둘 다** 필요하다.

    업로드 전 차단 검사   평상시의 재업로드를 막는다
    저장 시 CAS         검사 직후에 들어온 차단 경쟁을 잡는다

## 중단 후 재실행

상태 함수는 엄격하고(`WrongState`) 실행기는 멱등하다. 4,794개를 올리는
구간이라 도중에 끊길 수 있고, 전량 미러링이 세션과 함께 죽은 전례가 있다.
그래서 매번 **현재 상태를 먼저 보고 분기**한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol

from scraper import image_manifest as manifest_module
from scraper.image_manifest import (
    ACTIVE,
    DISABLED,
    PENDING,
    STALE,
    ConcurrentUpdate,
)


class ObjectStore(Protocol):
    """R2 어댑터. 주입받아 테스트에서 가짜로 바꾼다."""

    def put(self, object_key: str, body: bytes) -> None: ...

    def head(self, object_key: str) -> bool: ...

    def delete(self, object_key: str) -> None:
        """없는 객체를 지워도 성공으로 다룬다(멱등).

        GC 나 복구가 중간에 죽고 다시 돌면 이미 지운 것을 또 지우려 한다.
        거기서 멈추면 나머지 정리가 영원히 안 끝난다.
        """


@dataclass
class PublishResult:
    uploaded: int = 0
    replaced: int = 0
    unchanged: int = 0
    already_active: int = 0
    skipped_blocked: int = 0
    skipped_disabled: int = 0
    superseded: int = 0
    deleted_after_block: int = 0
    head_failed: int = 0
    conflicts: int = 0
    notes: List[str] = field(default_factory=list)


def _pending_rids(manifest: Dict[str, Any], shop: str) -> List[str]:
    prefix = f"{shop}:"
    return sorted(
        rid
        for rid, item in manifest["items"].items()
        if rid.startswith(prefix) and item.get("publication_status") == PENDING
    )


def publish_shop(
    path: Path,
    shop: str,
    store: ObjectStore,
    read_bytes: Callable[[str], bytes],
    result: Optional[PublishResult] = None,
    limit: Optional[int] = None,
    rids: Optional[List[str]] = None,
) -> PublishResult:
    """한 매장의 `pending` 항목을 올리고 `active` 로 바꾼다.

    `read_bytes(object_key)` 로 올릴 내용을 가져온다. bootstrap 은 로컬
    파일에서, 나중의 신규 수집은 방금 변환한 바이트에서 준다.

    항목 하나마다 저장한다. 한 번에 몰아 저장하면 중간에 죽었을 때 올린 것과
    manifest 가 어긋난다.

    `limit` 은 속도를 재려고 앞의 몇 개만 돌릴 때 쓴다. 나머지는 `pending` 으로
    남아 다음 실행이 이어받는다. 상태 전이는 달라지지 않는다.
    """
    outcome = result or PublishResult()
    current, token = manifest_module.load(path)

    pending = _pending_rids(current, shop)
    if rids is not None:
        requested = set(rids)
        pending = [rid for rid in pending if rid in requested]
    if limit is not None:
        pending = pending[:limit]

    for rid in pending:
        token = _publish_one(path, current, token, rid, store, read_bytes, outcome)
        # 각 항목마다 최신 상태를 다시 읽는다. 남이 그 사이에 차단했을 수 있다.
        current, token = manifest_module.load(path)

    return outcome


def replace_active(
    path: Path,
    rid: str,
    *,
    shop: str,
    source_key: str,
    content_hash: str,
    width: int,
    height: int,
    body: bytes,
    etag: Optional[str],
    last_modified: Optional[str],
    store: ObjectStore,
    result: Optional[PublishResult] = None,
) -> PublishResult:
    """새 객체를 확인한 뒤에만 공개 중인 사진을 교체한다.

    신규 사진의 pending 경로와 같은 안전 순서를 지키되, 교체 중 실패하면
    기존 active 객체를 계속 공개한다. 저장 직전에 차단이 들어온 경우에는
    CAS가 경합을 드러내고 `_recover_replacement`가 최신 상태로 다시 판단한다.
    """
    outcome = result or PublishResult()
    current, token = manifest_module.load(path)
    item = current["items"].get(rid)
    if item is None:
        return outcome

    status = item.get("publication_status")
    if status == DISABLED:
        outcome.skipped_disabled += 1
        return outcome
    if status != ACTIVE:
        return outcome

    previous_key = item.get("object_key")
    new_key = manifest_module.object_key_for(shop, content_hash)
    if manifest_module.is_blocked(current, new_key):
        outcome.skipped_blocked += 1
        return outcome

    if item.get("content_hash") == content_hash:
        manifest_module.record_unchanged(
            current,
            rid,
            source_key=source_key,
            width=width,
            height=height,
            etag=etag,
            last_modified=last_modified,
        )
        try:
            manifest_module.save(path, current, expected=token)
            outcome.unchanged += 1
        except ConcurrentUpdate:
            outcome.conflicts += 1
        return outcome

    store.put(new_key, body)
    if not store.head(new_key):
        outcome.head_failed += 1
        outcome.notes.append(f"{rid}: 교체 객체 HEAD 실패 ({new_key})")
        return outcome

    manifest_module.record_replacement(
        current,
        rid,
        shop=shop,
        source_key=source_key,
        content_hash=content_hash,
        width=width,
        height=height,
        etag=etag,
        last_modified=last_modified,
    )
    try:
        manifest_module.save(path, current, expected=token)
        outcome.replaced += 1
    except ConcurrentUpdate:
        outcome.conflicts += 1
        _recover_replacement(
            path,
            rid,
            shop,
            previous_key,
            new_key,
            source_key,
            content_hash,
            width,
            height,
            etag,
            last_modified,
            store,
            outcome,
        )
    return outcome


def _recover_replacement(
    path: Path,
    rid: str,
    shop: str,
    previous_key: Optional[str],
    uploaded_key: str,
    source_key: str,
    content_hash: str,
    width: int,
    height: int,
    etag: Optional[str],
    last_modified: Optional[str],
    store: ObjectStore,
    outcome: PublishResult,
) -> None:
    latest, token = manifest_module.load(path)
    if manifest_module.is_blocked(latest, uploaded_key):
        store.delete(uploaded_key)
        outcome.deleted_after_block += 1
        return

    item = latest["items"].get(rid)
    if item is None:
        return
    status = item.get("publication_status")
    current_key = item.get("object_key")
    if status == DISABLED:
        outcome.skipped_disabled += 1
        return
    if status == ACTIVE and current_key == uploaded_key:
        outcome.already_active += 1
        return
    if status != ACTIVE or current_key != previous_key:
        outcome.superseded += 1
        return

    manifest_module.record_replacement(
        latest,
        rid,
        shop=shop,
        source_key=source_key,
        content_hash=content_hash,
        width=width,
        height=height,
        etag=etag,
        last_modified=last_modified,
    )
    try:
        manifest_module.save(path, latest, expected=token)
        outcome.replaced += 1
    except ConcurrentUpdate:
        outcome.conflicts += 1
        outcome.notes.append(f"{rid}: 교체 복구 중 또 경합. 다음 실행으로 넘긴다")


def _publish_one(
    path: Path,
    manifest: Dict[str, Any],
    token: str,
    rid: str,
    store: ObjectStore,
    read_bytes: Callable[[str], bytes],
    outcome: PublishResult,
) -> str:
    item = manifest["items"].get(rid)
    if item is None:
        return token

    object_key = item.get("object_key")
    if not object_key:
        return token

    # ① 업로드 전 차단 검사. 여기서 막아야 객체가 R2 에 다시 올라가지 않는다.
    if manifest_module.is_blocked(manifest, object_key):
        outcome.skipped_blocked += 1
        return token

    status = item.get("publication_status")
    if status == DISABLED:
        outcome.skipped_disabled += 1
        return token
    if status == ACTIVE:
        outcome.already_active += 1
        return token
    if status != PENDING:
        # stale 은 mark_seen 이 먼저다. 여기서 손대지 않는다.
        return token

    # ② 업로드 → ③ 원격 확인. HEAD 가 아니라고 하면 activate 하지 않는다.
    store.put(object_key, read_bytes(object_key))
    if not store.head(object_key):
        outcome.head_failed += 1
        outcome.notes.append(f"{rid}: 업로드 후 HEAD 실패 ({object_key})")
        return token

    # ④ manifest 를 켜고 저장한다. 여기서 차단 경쟁이 드러날 수 있다.
    manifest_module.mark_active(manifest, rid, object_key)
    try:
        new_token = manifest_module.save(path, manifest, expected=token)
    except ConcurrentUpdate:
        outcome.conflicts += 1
        return _recover(path, rid, object_key, store, outcome)

    outcome.uploaded += 1
    return new_token


def _recover(
    path: Path,
    rid: str,
    uploaded_key: str,
    store: ObjectStore,
    outcome: PublishResult,
) -> str:
    """`ConcurrentUpdate` 뒤처리.

    **같은 manifest 를 다시 저장하지 않는다.** 재시도로 같은 메모리 상태를
    밀어 넣으면 CAS 가 막은 것을 그대로 되돌린다. 다시 읽고 다시 판단한다.

    판정 순서가 중요하다. **차단이 상태보다 먼저다.** 데이터가 어긋나
    `active + blocked` 가 동시에 있어도 차단이 이겨야 한다.
    """
    latest, token = manifest_module.load(path)

    # 1. 차단됐다 — 활성화 금지, 방금 올린 객체를 멱등 삭제
    if manifest_module.is_blocked(latest, uploaded_key):
        store.delete(uploaded_key)
        outcome.deleted_after_block += 1
        outcome.notes.append(f"{rid}: 업로드 직후 차단됨. 객체를 삭제했다 ({uploaded_key})")
        return token

    item = latest["items"].get(rid)
    if item is None:
        return token

    status = item.get("publication_status")
    current_key = item.get("object_key")

    # 2. 그 rid 만 disabled — 활성화 금지. **객체는 지우지 않는다.**
    #    다른 상품이 같은 사진을 쓰고 있을 수 있다. disabled 를 삭제 신호로
    #    읽으면 남의 멀쩡한 사진이 사라진다.
    if status == DISABLED:
        outcome.skipped_disabled += 1
        return token

    # 3. 이미 같은 키로 active — 남이 먼저 끝냈다
    if status == ACTIVE and current_key == uploaded_key:
        outcome.already_active += 1
        return token

    # 4. 같은 키로 여전히 pending — 우리 업로드는 유효하다. 다시 켠다
    if status == PENDING and current_key == uploaded_key:
        manifest_module.mark_active(latest, rid, uploaded_key)
        try:
            token = manifest_module.save(path, latest, expected=token)
            outcome.uploaded += 1
        except ConcurrentUpdate:
            # 두 번째 충돌은 재시도하지 않는다. 다음 실행이 이어받는다.
            outcome.conflicts += 1
            outcome.notes.append(f"{rid}: 복구 중 또 경합. 다음 실행으로 넘긴다")
        return token

    # 5. 다른 키로 바뀌었다 — 우리가 올린 것은 낡은 결과다. 버린다.
    #    객체는 지우지 않는다. 참조가 남았을 수 있고, 판단은 GC 의 몫이다.
    outcome.superseded += 1
    outcome.notes.append(
        f"{rid}: 그 사이 {current_key} 로 바뀌었다. 올린 {uploaded_key} 는 폐기"
    )
    return token
