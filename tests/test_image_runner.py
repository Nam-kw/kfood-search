"""실행기의 순서 계약을 고정한다.

manifest 상태만 보면 이 파일이 지키는 것들을 못 본다. **무엇이 R2 에
올라갔고 지워졌는지**가 여기서 갈린다.
"""

from __future__ import annotations

from typing import Dict, List

import pytest

from scraper import image_manifest as im
from scraper import image_runner

RID = "hmart:1:_"
OTHER = "hmart:2:_"
KEY = "images/hmart/abc.webp"


class FakeStore:
    """올린 것·확인한 것·지운 것을 기록한다."""

    def __init__(self, head_ok: bool = True) -> None:
        self.objects: Dict[str, bytes] = {}
        self.puts: List[str] = []
        self.heads: List[str] = []
        self.deletes: List[str] = []
        self.head_ok = head_ok

    def put(self, object_key: str, body: bytes) -> None:
        self.puts.append(object_key)
        self.objects[object_key] = body

    def head(self, object_key: str) -> bool:
        self.heads.append(object_key)
        return self.head_ok and object_key in self.objects

    def delete(self, object_key: str) -> None:
        self.deletes.append(object_key)
        self.objects.pop(object_key, None)  # 없어도 성공. 멱등이다


def body_for(object_key: str) -> bytes:
    return f"bytes for {object_key}".encode()


def seeded(tmp_path, *rids: str, content_hash: str = "abc"):
    """pending 항목을 만들고 저장한다."""
    path = tmp_path / "image-manifest.json"
    manifest = im.empty()
    for rid in rids or (RID,):
        im.record_pending(
            manifest,
            rid,
            shop="hmart",
            source_key="https://hmart-uae.com/a.jpg",
            content_hash=content_hash,
            width=226,
            height=226,
        )
    im.save(path, manifest)
    return path


def publish(path, store):
    return image_runner.publish_shop(path, "hmart", store, body_for)


# ---- 정상 경로 ---------------------------------------------------------


def test_pending_becomes_active_after_upload_and_head(tmp_path) -> None:
    path = seeded(tmp_path)
    store = FakeStore()

    outcome = publish(path, store)

    assert store.puts == [KEY] and store.heads == [KEY]
    manifest, _ = im.load(path)
    assert im.is_published(manifest, RID)
    assert outcome.uploaded == 1


def test_a_failed_head_does_not_activate(tmp_path) -> None:
    """HEAD 가 아니라고 하면 켜지 않는다. 없는 주소를 공개하면 404 다."""
    path = seeded(tmp_path)
    store = FakeStore(head_ok=False)

    outcome = publish(path, store)

    manifest, _ = im.load(path)
    assert not im.is_published(manifest, RID)
    assert outcome.head_failed == 1


# ---- 필수 계약 1: 차단된 키는 업로드조차 하지 않는다 ---------------------


def test_blocking_a_photo_stops_it_from_being_uploaded(tmp_path) -> None:
    """업로드 뒤에 막으면 객체는 이미 R2 에 올라간 뒤다. 삭제 요청이 무산된다.

    보통은 `block_object` 가 그 키를 쓰는 항목을 `disabled` 로 만들어 여기까지
    오지도 않는다. 어느 경로로 걸리든 **put·head 가 0회**여야 한다.
    """
    path = seeded(tmp_path)
    manifest, token = im.load(path)
    im.block_object(manifest, KEY, "takedown_request")
    im.save(path, manifest, expected=token)

    store = FakeStore()
    publish(path, store)

    assert store.puts == []
    assert store.heads == []


def test_the_pre_upload_block_check_stops_a_pending_item(tmp_path) -> None:
    """`pending` 인데 키가 차단된 상태를 직접 만들어 가드를 격리한다.

    보통은 `disabled` 가 먼저 걸러 여기 닿지 않지만, 그 한 겹에만 기대면
    manifest 를 손으로 고쳤거나 새 경로가 생겼을 때 차단된 객체가 R2 로
    되돌아간다. 업로드는 되돌리기 어렵다.
    """
    path = seeded(tmp_path)
    manifest, token = im.load(path)
    im.block_object(manifest, KEY, "takedown_request")
    manifest["items"][RID]["publication_status"] = im.PENDING  # 어긋난 상태
    im.save(path, manifest, expected=token)

    store = FakeStore()
    outcome = publish(path, store)

    assert store.puts == []
    assert store.heads == []
    assert outcome.skipped_blocked == 1


# ---- 필수 계약 2: 업로드 후 차단 경쟁 -----------------------------------


def block_midway(path, object_key: str):
    """업로드와 저장 사이에 남이 차단하는 상황을 만든다."""

    def hook(key: str) -> bytes:
        latest, token = im.load(path)
        im.block_object(latest, object_key, "takedown_request")
        im.save(latest_path_guard(path), latest, expected=token)
        return body_for(key)

    return hook


def latest_path_guard(path):
    return path


def test_a_block_that_lands_after_upload_deletes_the_object(tmp_path) -> None:
    """업로드 전 검사만으로는 못 막는 창이 있다. CAS 가 그것을 잡는다.

    켜지 않고, 방금 올린 객체를 멱등 삭제한다.
    """
    path = seeded(tmp_path)
    store = FakeStore()

    outcome = image_runner.publish_shop(path, "hmart", store, block_midway(path, KEY))

    assert store.puts == [KEY]          # 검사 시점엔 차단이 없었다
    assert store.deletes == [KEY]       # 경쟁을 확인하고 되돌렸다
    manifest, _ = im.load(path)
    assert not im.is_published(manifest, RID)
    assert outcome.deleted_after_block == 1


# ---- 필수 계약 3: rid 만 disabled 면 공유 객체를 지우지 않는다 -----------


def test_a_disabled_rid_does_not_delete_a_shared_object(tmp_path) -> None:
    """`disabled` 를 삭제 신호로 읽으면 남의 멀쩡한 사진이 사라진다.

    `blocked` 는 객체를 내리는 요청이고, `disabled` 는 그 상품만 내리는 것이다.
    """
    path = seeded(tmp_path, RID, OTHER)  # 두 상품이 같은 사진을 쓴다
    store = FakeStore()

    def disable_midway(key: str) -> bytes:
        latest, token = im.load(path)
        if latest["items"][RID]["publication_status"] == im.PENDING:
            im.disable(latest, RID, "operator")
            im.save(path, latest, expected=token)
        return body_for(key)

    outcome = image_runner.publish_shop(path, "hmart", store, disable_midway)

    assert store.deletes == []           # 공유 객체를 건드리지 않았다
    manifest, _ = im.load(path)
    assert manifest["items"][RID]["publication_status"] == im.DISABLED
    assert im.is_published(manifest, OTHER)   # 다른 상품은 계속 보인다
    assert outcome.skipped_disabled >= 1


# ---- 필수 계약 4: 중단 후 재실행 ----------------------------------------


def test_a_crash_between_upload_and_save_is_recoverable(tmp_path) -> None:
    """업로드는 됐는데 저장 전에 죽었다. 재실행이 이어받아야 한다."""
    path = seeded(tmp_path)
    store = FakeStore()

    # 1차: 업로드까지만 하고 죽는다
    class Boom(RuntimeError):
        pass

    def die_after_put(key: str) -> bytes:
        return body_for(key)

    original_head = store.head
    store.head = lambda key: (_ for _ in ()).throw(Boom())  # type: ignore[assignment]
    with pytest.raises(Boom):
        image_runner.publish_shop(path, "hmart", store, die_after_put)

    assert store.puts == [KEY]
    manifest, _ = im.load(path)
    assert manifest["items"][RID]["publication_status"] == im.PENDING  # 저장 전이었다

    # 2차: 재실행. 이미 올라간 객체를 확인하고 켠다
    store.head = original_head  # type: ignore[assignment]
    outcome = publish(path, store)

    manifest, _ = im.load(path)
    assert im.is_published(manifest, RID)
    assert outcome.uploaded == 1


# ---- 필수 계약 5: 이미 끝난 작업 ----------------------------------------


def test_a_second_run_uploads_nothing(tmp_path) -> None:
    """두 번째 실행이 같은 일을 반복하면 안 된다."""
    path = seeded(tmp_path)
    store = FakeStore()
    publish(path, store)

    outcome = publish(path, store)

    assert store.puts == [KEY]   # 1차의 한 번뿐
    assert outcome.uploaded == 0


def test_publish_can_be_limited_to_the_just_fetched_rid(tmp_path) -> None:
    path = seeded(tmp_path, RID, OTHER)
    store = FakeStore()

    image_runner.publish_shop(path, "hmart", store, body_for, rids=[OTHER])

    manifest, _ = im.load(path)
    assert manifest["items"][RID]["publication_status"] == im.PENDING
    assert manifest["items"][OTHER]["publication_status"] == im.ACTIVE


def test_an_item_activated_by_someone_else_is_skipped(tmp_path) -> None:
    """처리 목록을 만든 뒤 남이 먼저 켤 수 있다. 그때 다시 올리면 안 된다."""
    path = seeded(tmp_path, RID, OTHER, content_hash="abc")
    # 두 상품이 같은 사진을 쓰므로 객체 키가 같다. 첫 항목을 처리하는 동안
    # 남이 둘째를 켜버리는 상황을 만든다.
    store = FakeStore()
    done = {"n": 0}

    def activate_other_midway(key: str) -> bytes:
        done["n"] += 1
        if done["n"] == 1:
            latest, token = im.load(path)
            latest["items"][OTHER]["publication_status"] = im.ACTIVE
            im.save(path, latest, expected=token)
        return body_for(key)

    outcome = image_runner.publish_shop(path, "hmart", store, activate_other_midway)

    assert outcome.already_active == 1
    assert store.puts == [KEY]   # 둘째는 다시 올리지 않았다


# ---- 필수 계약 6: 다른 키로 바뀌면 폐기 ---------------------------------


def test_a_result_for_a_superseded_key_is_discarded(tmp_path) -> None:
    """그 사이 사진이 바뀌었다면 우리가 올린 것은 낡은 결과다.

    켜지 않고 버린다. 객체는 지우지 않는다 — 참조가 남았을 수 있고 판단은 GC 몫이다.
    """
    path = seeded(tmp_path)
    store = FakeStore()

    def swap_midway(key: str) -> bytes:
        latest, token = im.load(path)
        if latest["items"][RID]["object_key"] == KEY:
            # 남이 먼저 올리고 새 사진으로 교체까지 마쳤다
            im.mark_active(latest, RID, KEY)
            im.record_replacement(
                latest,
                RID,
                shop="hmart",
                source_key="https://hmart-uae.com/a.jpg",
                content_hash="def",
                width=226,
                height=226,
            )
            im.save(path, latest, expected=token)
        return body_for(key)

    outcome = image_runner.publish_shop(path, "hmart", store, swap_midway)

    manifest, _ = im.load(path)
    assert manifest["items"][RID]["object_key"] == "images/hmart/def.webp"
    assert store.deletes == []
    assert outcome.superseded == 1


# ---- 공개 중인 사진 교체 ------------------------------------------------


def active(tmp_path):
    path = seeded(tmp_path)
    manifest, token = im.load(path)
    im.mark_active(manifest, RID, KEY)
    im.save(path, manifest, expected=token)
    return path


def replace(path, store, content_hash="new"):
    return image_runner.replace_active(
        path,
        RID,
        shop="hmart",
        source_key="https://hmart-uae.com/new.jpg",
        content_hash=content_hash,
        width=560,
        height=420,
        body=b"new body",
        etag='"new"',
        last_modified=None,
        store=store,
    )


def test_replacement_is_published_only_after_put_and_head(tmp_path) -> None:
    path = active(tmp_path)
    store = FakeStore()

    outcome = replace(path, store)

    new_key = "images/hmart/new.webp"
    assert store.puts == [new_key]
    assert store.heads == [new_key]
    manifest, _ = im.load(path)
    assert manifest["items"][RID]["object_key"] == new_key
    assert manifest["items"][RID]["publication_status"] == im.ACTIVE
    assert manifest["retired_objects"][KEY]["reason"] == "image_replaced"
    assert outcome.replaced == 1


def test_failed_replacement_head_keeps_the_old_photo(tmp_path) -> None:
    path = active(tmp_path)
    store = FakeStore(head_ok=False)

    outcome = replace(path, store)

    manifest, _ = im.load(path)
    assert manifest["items"][RID]["object_key"] == KEY
    assert manifest["items"][RID]["source_key"].endswith("/a.jpg")
    assert outcome.head_failed == 1


def test_same_content_updates_the_source_without_upload(tmp_path) -> None:
    path = active(tmp_path)
    store = FakeStore()

    outcome = replace(path, store, content_hash="abc")

    assert store.puts == [] and store.heads == []
    manifest, _ = im.load(path)
    assert manifest["items"][RID]["source_key"].endswith("/new.jpg")
    assert manifest["items"][RID]["object_key"] == KEY
    assert outcome.unchanged == 1


def test_disabled_item_cannot_be_replaced(tmp_path) -> None:
    path = active(tmp_path)
    manifest, token = im.load(path)
    im.disable(manifest, RID, "operator")
    im.save(path, manifest, expected=token)
    store = FakeStore()

    outcome = replace(path, store)

    assert store.puts == [] and store.heads == []
    assert outcome.skipped_disabled == 1


# ---- 매장 격리 ----------------------------------------------------------


def test_publishing_one_shop_leaves_other_shops_pending(tmp_path) -> None:
    """canary 는 한 매장만 연다. 다른 매장이 딸려 나가면 안 된다."""
    path = tmp_path / "image-manifest.json"
    manifest = im.empty()
    for rid, shop in ((RID, "hmart"), ("asaks:9:_", "asaks")):
        im.record_pending(
            manifest,
            rid,
            shop=shop,
            source_key="https://x/a.jpg",
            content_hash="abc",
            width=1,
            height=1,
        )
    im.save(path, manifest)

    store = FakeStore()
    publish(path, store)

    manifest, _ = im.load(path)
    assert im.is_published(manifest, RID)
    assert manifest["items"]["asaks:9:_"]["publication_status"] == im.PENDING
    assert store.puts == [KEY]
