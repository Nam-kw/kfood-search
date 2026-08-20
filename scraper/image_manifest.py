"""상품 이미지 manifest — 상품과 이미지의 연결, 그리고 공개 상태.

R2 객체 키는 `images/{shop}/{content_hash}.webp` 이고 상품 정보를 담지 않는다.
어느 상품이 어느 객체를 쓰는지는 **경로가 아니라 이 파일**이 안다.

`data/image-manifest.json` 에 두고 저장소에 커밋한다. 프런트엔드가 읽기
때문이 아니다(프런트엔드는 `public/data/` 만 본다). 다음 실행이 이전 상태를
알아야 하고, 삭제·비활성화가 영구히 남아야 하고, 봇과 개발 환경이 같은 상태를
봐야 하기 때문이다.

## 두 상태를 섞지 않는다

    publication_status   화면에 보일지     pending | active | stale | disabled
    last_fetch_status    수집이 됐는지     success | error

수집이 실패해도 **이미 올라간 사진은 계속 보인다.** 둘을 한 필드로 합치면
일시적인 5xx 하나에 사진이 사라진다.

## 상품 소멸에 `disabled` 를 쓰지 않는다

`disabled` 는 사람이 내린 것이고 자동으로 되살아나지 않는다. 상품이 하루
품절됐다 돌아오는 것까지 `disabled` 로 처리하면 그 사진은 영영 죽는다.
일반 소멸은 `stale` 이고, 다시 나타나면 `active` 로 돌아온다.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

SCHEMA_VERSION = 1

PENDING = "pending"
ACTIVE = "active"
STALE = "stale"
DISABLED = "disabled"

FETCH_SUCCESS = "success"
FETCH_ERROR = "error"


class WrongState(ValueError):
    """상태 기계가 허용하지 않는 전이를 요청했다.

    호출자 **코드**의 실수이지 데이터 상태가 아니다. 조용히 넘기면 잘못된
    공개나 고아 객체가 아무도 모르게 생긴다.

    `disabled` 만 예외로 조용히 넘긴다. 그것은 수집기가 매 실행마다 마주치는
    정상 데이터 상태라, 예외로 만들면 정상 실행이 멈춘다.
    """

    def __init__(self, rid: str, func: str, status: Optional[str], allowed: str) -> None:
        super().__init__(f"{func}({rid}): {status} 는 허용되지 않는다. 허용: {allowed}")
        self.rid = rid
        self.status = status

# 사라진 상품의 사본을 얼마나 붙들고 있을지. 되돌아오는 상품이 흔하다.
GRACE_DAYS = 30

# 이미지 점검은 주 1회다. 상품 데이터의 `fresh`(일 단위)와 기준이 다르다.
# 하루 여유를 둬서 점검이 조금 늦어도 stale 로 오인하지 않는다.
IMAGE_FRESH_DAYS = 8


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def isoformat(value: datetime) -> str:
    """`data/manifest.json` 과 같은 표기를 쓴다."""
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def empty() -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "shops": {},
        "items": {},
        "blocked_objects": {},
        "retired_objects": {},
    }


class ConcurrentUpdate(RuntimeError):
    """읽은 뒤 남이 먼저 저장했다. 덮어쓰지 않고 멈춘다.

    **다시 저장하지 마라.** 같은 메모리 상태를 재시도로 밀어 넣으면 이 검사가
    막은 것을 그대로 되돌린다. 최신 manifest 를 다시 읽고 다시 판단해야 한다.
    """


def fingerprint(path: Path) -> str:
    """파일 내용의 지문. 없으면 빈 문자열."""
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> Tuple[Dict[str, Any], str]:
    """manifest 와 **지문**을 함께 돌려준다.

    지문은 저장할 때 되돌려주는 용도다. 그 사이 남이 저장했으면 거기서 막힌다.
    읽을 때는 잠금을 잡지 않는다 — 저장 시점에만 비교하면 충분하다.
    """
    if not path.exists():
        return empty(), ""
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    payload.setdefault("schema_version", SCHEMA_VERSION)
    payload.setdefault("shops", {})
    payload.setdefault("items", {})
    payload.setdefault("blocked_objects", {})
    payload.setdefault("retired_objects", {})
    return payload, fingerprint(path)


def save(path: Path, manifest: Dict[str, Any], expected: Optional[str] = None) -> str:
    """저장하고 **새 지문**을 돌려준다.

    임시 파일에 완성한 뒤 원자적으로 교체한다. 중간 상태로 남으면 안 되는
    이유가 있다. 이미지가 교체될 때 새 해시 기록과 옛 객체의 유예 시각이
    한 번에 저장돼야 하는데, 따로 쓰면 그 사이에 프로세스가 죽었을 때 옛
    객체를 언제부터 안 쓰는지 영영 알 수 없게 된다.

    **`replace()` 만으로는 부족하다.** 그것은 반쯤 저장되는 것을 막을 뿐,
    오래된 쓰기가 최신 차단 기록을 덮는 것은 막지 못한다.

        A: 차단 전 manifest 로드
        B: block_object 실행·저장
        A: 오래된 manifest 저장     → blocked_objects 소실

    그래서 `expected` 지문을 받아 **교체 직전에 다시 확인**한다. 확인과 교체를
    같은 잠금 안에서 하므로 그 사이에 창이 없다. 차단 기록은 한 번 사라지면
    복구할 근거가 없다.

    **잠금은 이 구간만 잡는다.** 업로드·HEAD 같은 네트워크 작업 중에 쥐고
    있으면 다른 작업이 전부 선다.

    새 지문을 돌려주는 이유: 같은 프로세스가 두 번째로 저장할 때 옛 지문을
    들고 있으면 스스로 막힌다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    # 임시 파일은 manifest 와 같은 디렉터리에 둔다. 다른 파일시스템이면
    # os.replace 의 원자성이 깨진다. 이름에 pid 를 넣어 동시 저장이 서로의
    # 임시 파일에 섞여 쓰지 않게 한다.
    temp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    lock_path = path.with_name(f"{path.name}.lock")
    try:
        with temp.open("w", encoding="utf-8") as handle:
            json.dump(manifest, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")

        with lock_path.open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                if expected is not None and fingerprint(path) != expected:
                    raise ConcurrentUpdate(
                        f"{path.name} 이 읽은 뒤 바뀌었다. 다시 읽고 다시 판단하라."
                    )
                os.replace(temp, path)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    finally:
        temp.unlink(missing_ok=True)

    return fingerprint(path)


# ---- 항목 상태 ---------------------------------------------------------


def record_pending(
    manifest: Dict[str, Any],
    rid: str,
    *,
    shop: str,
    source_key: str,
    content_hash: str,
    width: int,
    height: int,
    etag: Optional[str] = None,
    last_modified: Optional[str] = None,
) -> Dict[str, Any]:
    """**신규 상품과 bootstrap 전용.** 아직 R2 에 없는 사진을 등록한다.

    `pending` 이 있어야 매장 단위로 나눠 공개할 수 있다. 별도 환경변수 없이
    "올린 매장이 곧 공개된 매장" 이 된다.

    **이미 공개 중인 항목을 강등하지 않는다.** 새 사진으로 바꾸는 일은
    `record_replacement` 가 한다. 여기서 바로 갈아치우면 두 가지가 깨진다.

    - R2 업로드가 실패하는 동안 카드가 빈다. "갱신 실패해도 기존 이미지는
      계속 공개" 계약과 정면으로 어긋난다
    - **옛 object_key 가 manifest 에서 사라진다.** 그러면 GC 가 그 객체를
      영영 모르고 고아로 남는다. 이쪽이 더 나쁘다

    `disabled` 도 건드리지 않는다. 사람이 내린 것을 수집기가 되살리면
    삭제 요청이 무의미해진다.

    허용 상태: 없음 · `pending`. `active`·`stale` 은 **이미 업로드된 객체**를
    가리키므로 여기서 덮어쓰면 그 키가 사라져 GC 가 영영 모른다.
    """
    existing = manifest["items"].get(rid)
    if existing is not None:
        status = existing.get("publication_status")
        if status == DISABLED:
            return existing
        if status != PENDING:
            raise WrongState(rid, "record_pending", status, "없음 · pending")

    # 차단된 사진이면 새 상품이 그것을 다시 끌어오지 못하게 한다.
    # 다른 상품이 같은 사진을 쓰고 있었다면 차단이 뚫린다.
    if is_blocked(manifest, object_key_for(shop, content_hash)):
        return existing or {}

    item = {
        **(existing or {}),
        "source_key": source_key,
        "content_hash": content_hash,
        "object_key": object_key_for(shop, content_hash),
        "width": width,
        "height": height,
        "etag": etag,
        "last_modified": last_modified,
        "publication_status": PENDING,
        "last_fetch_status": FETCH_SUCCESS,
        "last_error": None,
        "missing_since": None,
    }
    manifest["items"][rid] = item
    return item


def record_replacement(
    manifest: Dict[str, Any],
    rid: str,
    *,
    shop: str,
    source_key: str,
    content_hash: str,
    width: int,
    height: int,
    etag: Optional[str] = None,
    last_modified: Optional[str] = None,
    now: Optional[datetime] = None,
) -> None:
    """사진이 바뀌었다. **새 객체를 R2 에 올리고 HEAD 로 확인한 뒤** 호출한다.

    업로드가 먼저이고 manifest 가 나중이다. 그래야 교체 도중에도 옛 사진이
    계속 보인다.

    옛 키의 은퇴까지 **이 함수가 직접 기록한다.** 옛 키를 돌려주고 호출자가
    나중에 넣게 하면, 호출 누락이나 중간 예외로 옛 키를 또 잃는다. 지금
    고치려는 결함을 형태만 바꿔 되살리는 셈이다.
    """
    item = manifest["items"].get(rid)
    if item is None:
        raise WrongState(rid, "record_replacement", None, "active")
    status = item.get("publication_status")
    if status == DISABLED:
        return
    if status != ACTIVE:
        # `pending` 의 객체는 공개가 확정되지 않았다. R2 에 없을 수도 있고,
        # 업로드 후 저장 직전에 죽었다면 이미 있을 수도 있다. 어느 쪽인지
        # 모르는 채로 은퇴시키면 안 된다. 올바른 경로는 mark_active 다.
        # `stale` 은 mark_seen 으로 되살린 뒤에 교체해야 한다.
        raise WrongState(rid, "record_replacement", status, "active")

    previous_key = item.get("object_key")
    new_key = object_key_for(shop, content_hash)

    # 차단된 사진으로는 교체하지 않는다. 매장이 내려간 사진을 다시 올려도
    # 우리 쪽에서 되살아나면 안 된다.
    if is_blocked(manifest, new_key):
        return

    item.update(
        {
            "source_key": source_key,
            "content_hash": content_hash,
            "object_key": new_key,
            "width": width,
            "height": height,
            "etag": etag,
            "last_modified": last_modified,
            "publication_status": ACTIVE,
            "last_fetch_status": FETCH_SUCCESS,
            "last_error": None,
            "missing_since": None,
        }
    )

    # 새 키가 은퇴 대기열에 있었다면 되살아난 것이다. 지우면 안 된다.
    manifest.setdefault("retired_objects", {}).pop(new_key, None)

    # 옛 키를 아무도 안 쓰게 됐을 때만 대기열에 넣는다. 여러 상품이 같은
    # 사진을 공유하므로 하나가 바뀌었다고 객체가 놀고 있는 것은 아니다.
    if previous_key and previous_key != new_key:
        if previous_key not in _all_object_keys(manifest):
            manifest["retired_objects"][previous_key] = {
                "unreferenced_since": isoformat(now or utc_now()),
                "reason": "image_replaced",
            }


def _all_object_keys(manifest: Dict[str, Any]) -> set:
    """어떤 상태로든 항목이 가리키고 있는 객체 키. 은퇴 판정에만 쓴다."""
    return {
        item["object_key"]
        for item in manifest["items"].values()
        if item.get("object_key")
    }


def object_key_for(shop: str, content_hash: str) -> str:
    return f"images/{shop}/{content_hash}.webp"


# ---- 차단 (takedown) --------------------------------------------------


def is_blocked(manifest: Dict[str, Any], object_key: Optional[str]) -> bool:
    return bool(object_key) and object_key in manifest.get("blocked_objects", {})


def block_object(
    manifest: Dict[str, Any],
    object_key: str,
    reason: str,
    now: Optional[datetime] = None,
) -> List[str]:
    """이미지 하나를 내린다. 그것을 쓰는 **모든 rid** 에서 사라진다.

    상품 소멸과 다른 일이다. 같은 사진을 여러 rid 가 공유하므로 rid 하나만
    `stale` 로 바꿔서는 **다른 rid 를 통해 계속 공개된다.** 저작권 삭제 요청에
    그걸로는 대응이 안 된다.

    차단은 `object_key` 단위라 **그 매장의 사용만** 내려간다. 같은 사진을 파는
    다른 매장은 해시가 같아도 키가 달라 영향이 없다(`images/{shop}/{hash}.webp`).
    제조사·저작권자가 전 매장 차단을 요구하면 그때 해시 단위를 따로 만든다.

    은퇴 대기열을 거치지 않는다. 30일을 기다릴 일이 아니다. 호출자가 이 함수
    뒤에 R2 객체 삭제와 캐시 purge 를 한다.

    돌려주는 것은 영향받은 rid 목록이다. 무엇이 내려갔는지 기록에 남기라고 준다.
    """
    blocked = manifest.setdefault("blocked_objects", {})
    # 최초 차단 시각을 지킨다. 다시 부를 때마다 갱신하면 "언제 내렸는지" 가
    # 사라진다. `missing_since` 와 같은 이유다. 차단은 영구 기록이고 그 시각이
    # 기록의 핵심이다.
    blocked[object_key] = {
        "blocked_at": blocked.get(object_key, {}).get("blocked_at")
        or isoformat(now or utc_now()),
        "reason": reason,
    }
    # 대기열에 있었다면 뺀다. 즉시 삭제 대상이라 유예를 기다리지 않는다.
    manifest.setdefault("retired_objects", {}).pop(object_key, None)

    affected = []
    for rid, item in manifest["items"].items():
        if item.get("object_key") == object_key:
            item["publication_status"] = DISABLED
            item["disabled_reason"] = reason
            affected.append(rid)
    return affected


def mark_active(manifest: Dict[str, Any], rid: str, expected_object_key: str) -> None:
    """R2 업로드와 원격 HEAD 확인이 끝난 뒤에만 부른다.

    `expected_object_key` 는 **호출자가 방금 확인한 키**다. manifest 의 키와
    같은지 대조해, 엉뚱한 항목을 켜는 실수를 막는다.

    이 함수가 증명하는 것은 키 일치뿐이다. **HEAD 성공 자체를 증명하지는
    않는다.** 업로드 → HEAD 성공 → mark_active 순서는 여전히 호출자 책임이다.

    불일치는 조용히 넘기지 않고 예외로 드러낸다. 조용히 무시하면 안 올린
    주소가 공개된 채 아무도 모른다.
    """
    item = manifest["items"].get(rid)
    if item is None:
        raise WrongState(rid, "mark_active", None, "pending")
    status = item.get("publication_status")
    if status == DISABLED:
        return
    if status != PENDING:
        # `stale` 을 여기로 되살리면 mark_seen 을 건너뛴다.
        # 이미 `active` 면 다시 켤 것이 없다 — 호출부가 건너뛰어야 한다.
        raise WrongState(rid, "mark_active", status, "pending")
    if item.get("object_key") != expected_object_key:
        raise ValueError(
            f"{rid}: 확인한 키와 manifest 가 다르다 "
            f"({expected_object_key} != {item.get('object_key')})"
        )
    # 여기에 차단 검사를 두지 않는다. `block_object` 가 그 키를 쓰는 rid 를 전부
    # `disabled` 로 만들고, 위에서 이미 걸러진다. 도달하지 않는 방어를 남기면
    # 지켜지는지 확인할 방법이 없다.
    item["publication_status"] = ACTIVE
    item["missing_since"] = None


def mark_missing(manifest: Dict[str, Any], rid: str, now: Optional[datetime] = None) -> None:
    """상품이 수집 결과에서 사라졌다. 사본은 유예 기간 동안 남긴다.

    `missing_since` 는 **처음 사라졌을 때만** 쓴다. 매일 덮어쓰면 유예가
    영원히 갱신되어 30일이 오지 않는다.
    """
    item = manifest["items"].get(rid)
    if item is None or item.get("publication_status") == DISABLED:
        return

    # 시각은 어느 상태든 찍는다. 이게 없으면 GC 가 "언제부터 없었는지" 를 몰라
    # 30일을 셀 수 없다. `pending` 행이 영원히 쌓이는 것도 이걸로 정리한다.
    if not item.get("missing_since"):
        item["missing_since"] = isoformat(now or utc_now())

    # 공개 상태를 내리는 것은 `active` 뿐이다.
    # `pending` 은 아직 R2 에 없으므로 `stale` 로 만들면 안 된다. 그랬다가
    # 상품이 돌아오면 `mark_seen` 이 `active` 로 올려 없는 주소를 공개한다.
    if item.get("publication_status") == ACTIVE:
        item["publication_status"] = STALE


def mark_seen(manifest: Dict[str, Any], rid: str) -> None:
    """사라졌던 상품이 돌아왔다. 사진도 같이 돌아온다.

    `disabled` 는 되살리지 않는다. 그것만이 자동 복구의 예외다.
    """
    item = manifest["items"].get(rid)
    if item is None:
        return

    status = item.get("publication_status")
    if status == STALE:
        # 되살릴 것은 `stale` 뿐이다. 이 조건이 `disabled` 도 함께 막는다.
        item["publication_status"] = ACTIVE
        item["missing_since"] = None
    elif status == PENDING:
        # 승격하지 않는다. 아직 R2 에 없다. 시계만 멈춘다.
        item["missing_since"] = None


def record_fetch_error(manifest: Dict[str, Any], rid: str, reason: str) -> None:
    """갱신에 실패했다. **공개 상태는 건드리지 않는다.**

    일시적인 5xx 하나로 이미 잘 보이던 사진을 내리지 않는다.
    """
    item = manifest["items"].get(rid)
    if item is None:
        return
    item["last_fetch_status"] = FETCH_ERROR
    item["last_error"] = reason


def record_fetch_success(manifest: Dict[str, Any], rid: str) -> None:
    """내용이 그대로였다(304 또는 같은 해시). 항목을 더 건드리지 않는다.

    4,855개의 시각을 매일 갱신하면 manifest 전체가 매일 바뀌어 diff 가
    무의미해진다. 정상 확인은 매장 단위 한 줄로 끝낸다.
    """
    item = manifest["items"].get(rid)
    if item is None:
        return
    item["last_fetch_status"] = FETCH_SUCCESS
    item["last_error"] = None


def disable(manifest: Dict[str, Any], rid: str, reason: str) -> None:
    """사람이 내린다. 수집기는 이것을 되돌리지 못한다.

    사유를 `last_error` 가 아니라 `disabled_reason` 에 쓴다. `last_error` 는
    `last_fetch_status` 와 짝인 수집 필드다. 운영자 사유를 거기 섞으면
    "공개 상태와 수집 상태를 분리한다" 는 원칙이 코드에서 깨지고, 다음
    수집이 성공할 때 `last_error = None` 으로 사유가 지워진다.
    """
    item = manifest["items"].get(rid)
    if item is None:
        return
    item["publication_status"] = DISABLED
    item["disabled_reason"] = reason


# ---- 조회 -------------------------------------------------------------


def is_published(manifest: Dict[str, Any], rid: str) -> bool:
    item = manifest["items"].get(rid)
    return bool(item) and item.get("publication_status") == ACTIVE


def public_url(manifest: Dict[str, Any], rid: str, base_url: str) -> Optional[str]:
    """인덱서가 `im` 을 만들 때 쓴다. `active` 가 아니면 아무것도 내보내지 않는다."""
    if not is_published(manifest, rid):
        return None
    return f"{base_url.rstrip('/')}/{manifest['items'][rid]['object_key']}"


def referenced_object_keys(
    manifest: Dict[str, Any], now: Optional[datetime] = None
) -> set:
    """GC 가 지우면 안 되는 객체.

        active                       보호
        pending                      보호        ← 행이 있는 동안
        stale + missing_since 30일 내   보호
        stale + 30일 초과              해제
        disabled                     보호하지 않음

    `active` 만 세면 유예 중인 `stale` 의 사본이 즉시 지워져 30일 유예가
    하루도 동작하지 않는다.

    **`pending` 도 보호한다.** 그 객체가 R2 에 없다고 단정할 수 없다.
    `업로드 → HEAD → mark_active → save` 에서 `save` 직전에 죽으면 객체는
    있는데 manifest 는 `pending` 으로 남는다. 그때 보호하지 않으면 GC 가
    **활성화하려던 객체를 지우고**, 다음 실행이 죽은 주소를 공개한다.

    비대칭이 명확하다. 아직 없는 키를 보호해도 지킬 대상이 없어 비용이 0 이지만,
    이미 올라간 것을 안 지키면 실물이 지워진다.

    `pending` 의 보호는 **행의 존재를 따른다.** 사라진 `pending` 행은 GC 의
    만료 정리가 지우고, 행이 없어진 뒤에야 객체가 수거 대상이 된다.

    `disabled` 는 보호하지 않는다. takedown 은 객체를 지우려는 것이다.
    차단된 객체가 여기서 빠지는 것도 그 규칙을 통해서다 — `block_object` 가
    그 키를 쓰는 rid 를 전부 `disabled` 로 만든다. 차단을 따로 검사하지 않는다.
    """
    moment = now or utc_now()
    cutoff = moment - timedelta(days=GRACE_DAYS)
    keys = set()
    for item in manifest["items"].values():
        key = item.get("object_key")
        if not key:
            continue
        status = item.get("publication_status")
        if status in (ACTIVE, PENDING):
            keys.add(key)
        elif status == STALE:
            since = item.get("missing_since")
            if not since or parse_time(since) > cutoff:
                keys.add(key)
    return keys


# ---- 매장 관측 ---------------------------------------------------------


def record_shop_attempt(
    manifest: Dict[str, Any], shop: str, now: Optional[datetime] = None
) -> None:
    moment = isoformat(now or utc_now())
    manifest["shops"][shop] = {
        **manifest["shops"].get(shop, {}),
        "last_attempt_at": moment,
    }


def record_shop_success(
    manifest: Dict[str, Any], shop: str, now: Optional[datetime] = None
) -> None:
    moment = isoformat(now or utc_now())
    manifest["shops"][shop] = {
        **manifest["shops"].get(shop, {}),
        "last_attempt_at": moment,
        "last_success_at": moment,
        "status": "fresh",
        "last_error": None,
    }


def record_shop_error(
    manifest: Dict[str, Any], shop: str, error: str, now: Optional[datetime] = None
) -> None:
    manifest["shops"][shop] = {
        **manifest["shops"].get(shop, {}),
        "last_attempt_at": isoformat(now or utc_now()),
        "status": "stale",
        "last_error": error,
    }


def shop_status(
    manifest: Dict[str, Any], shop: str, now: Optional[datetime] = None
) -> str:
    """이미지의 `fresh` 는 상품 데이터의 `fresh` 와 기준이 다르다.

    상품 데이터는 매일 수집하지만 이미지 점검은 주 1회다. 같은 잣대를 쓰면
    정상인 manifest 가 며칠 뒤 stale 로 오인된다.
    """
    meta = manifest["shops"].get(shop)
    if not meta or not meta.get("last_success_at"):
        return "unavailable"
    moment = now or utc_now()
    age = moment - parse_time(meta["last_success_at"])
    return "fresh" if age <= timedelta(days=IMAGE_FRESH_DAYS) else "stale"


def reconcile(
    manifest: Dict[str, Any],
    shop: str,
    present_rids: Iterable[str],
    now: Optional[datetime] = None,
) -> None:
    """이번 수집에 있던 rid 와 manifest 를 맞춘다.

    한 매장만 처리한다. 수집이 실패한 매장의 상품을 '사라졌다' 로 읽으면
    수집 오류 한 번에 그 매장 사진이 전부 stale 이 된다.
    """
    present = set(present_rids)
    moment = now or utc_now()
    prefix = f"{shop}:"
    for rid, item in manifest["items"].items():
        if not rid.startswith(prefix):
            continue
        if rid in present:
            mark_seen(manifest, rid)
        elif item.get("publication_status") in (ACTIVE, PENDING):
            mark_missing(manifest, rid, moment)
