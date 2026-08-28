"""이미지 manifest 의 상태 전이 계약을 고정한다.

여기서 지키는 것은 세 가지다.

    수집 실패가 공개를 내리지 않는다
    상품이 사라졌다 돌아오면 사진도 돌아온다 — 단 `disabled` 는 예외
    유예 중인 사본은 GC 가 지우지 않는다
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from scraper import image_manifest as im

NOW = datetime(2026, 8, 20, 12, 0, tzinfo=timezone.utc)
RID = "asaks:123:456"


def activate(manifest: dict, rid: str) -> None:
    """업로드·HEAD 확인을 마친 호출자를 흉내낸다."""
    im.mark_active(manifest, rid, manifest["items"][rid]["object_key"])


def seeded(status: str = im.ACTIVE, **overrides) -> dict:
    manifest = im.empty()
    im.record_pending(
        manifest,
        RID,
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash="abc",
        width=560,
        height=420,
    )
    manifest["items"][RID]["publication_status"] = status
    manifest["items"][RID].update(overrides)
    return manifest


# ---- pending → active --------------------------------------------------


def test_new_item_starts_pending_not_active() -> None:
    """업로드 전에 공개되면 아직 없는 주소가 카드에 들어가 404 가 난다."""
    manifest = im.empty()
    item = im.record_pending(
        manifest,
        RID,
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash="abc",
        width=560,
        height=420,
    )
    assert item["publication_status"] == im.PENDING
    assert not im.is_published(manifest, RID)
    assert item["object_key"] == "images/asaks/abc.webp"


def test_pending_becomes_active_after_upload() -> None:
    manifest = seeded(im.PENDING)
    activate(manifest, RID)
    assert im.is_published(manifest, RID)


def test_public_url_only_for_active() -> None:
    manifest = seeded(im.PENDING)
    assert im.public_url(manifest, RID, "https://images.korea-in-uae.com") is None
    activate(manifest, RID)
    assert (
        im.public_url(manifest, RID, "https://images.korea-in-uae.com")
        == "https://images.korea-in-uae.com/images/asaks/abc.webp"
    )


def pending_call(manifest: dict, rid: str = RID, content_hash: str = "abc"):
    return im.record_pending(
        manifest,
        rid,
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash=content_hash,
        width=560,
        height=420,
    )


def replace_with(manifest: dict, rid: str, content_hash: str, now=NOW) -> None:
    """업로드·HEAD 확인을 마치고 교체를 기록하는 호출자를 흉내낸다."""
    im.record_replacement(
        manifest,
        rid,
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash=content_hash,
        width=560,
        height=420,
        now=now,
    )


@pytest.mark.parametrize("status", [im.ACTIVE, im.STALE])
def test_record_pending_refuses_states_that_own_an_uploaded_object(status: str) -> None:
    """`active` 도 `stale` 도 이미 R2 에 올라간 객체를 가리킨다.

    여기서 덮어쓰면 옛 키가 manifest 에서 사라져 GC 가 영영 모른다. 고아로 남는다.
    조용히 넘기면 그 사고를 아무도 눈치채지 못한다.
    """
    manifest = seeded(status)
    with pytest.raises(im.WrongState):
        pending_call(manifest, content_hash="def")
    assert manifest["items"][RID]["object_key"] == "images/asaks/abc.webp"


def test_record_pending_is_idempotent_on_pending() -> None:
    """재실행이 안전해야 한다. 중단 후 다시 도는 일이 실제로 있었다."""
    manifest = seeded(im.PENDING)
    pending_call(manifest, content_hash="abc")
    assert manifest["items"][RID]["publication_status"] == im.PENDING


@pytest.mark.parametrize("status", [im.ACTIVE, im.STALE])
def test_mark_active_refuses_anything_but_pending(status: str) -> None:
    """`stale` 을 여기로 되살리면 mark_seen 을 건너뛴다."""
    manifest = seeded(status)
    with pytest.raises(im.WrongState):
        im.mark_active(manifest, RID, "images/asaks/abc.webp")


@pytest.mark.parametrize("status", [im.PENDING, im.STALE])
def test_replacement_refuses_anything_but_active(status: str) -> None:
    """`pending` 의 객체는 공개가 확정되지 않았다.

    R2 에 없을 수도 있고, 업로드 후 저장 직전에 죽었다면 이미 있을 수도 있다.
    어느 쪽인지 모르는 채로 은퇴시키면 안 된다.
    """
    manifest = seeded(status)
    with pytest.raises(im.WrongState):
        replace_with(manifest, RID, "def")
    assert manifest.get("retired_objects", {}) == {}


def test_returning_stale_must_go_through_mark_seen_first() -> None:
    """상태 기계가 순서를 강제한다. 주석에만 적힌 약속은 지켜지지 않는다."""
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)

    with pytest.raises(im.WrongState):
        replace_with(manifest, RID, "def")

    im.mark_seen(manifest, RID)
    replace_with(manifest, RID, "def")
    assert im.is_published(manifest, RID)
    assert manifest["items"][RID]["object_key"] == "images/asaks/def.webp"


@pytest.mark.parametrize(
    "call",
    [
        lambda m: pending_call(m, content_hash="zzz"),
        lambda m: im.mark_active(m, RID, "images/asaks/abc.webp"),
        lambda m: replace_with(m, RID, "zzz"),
    ],
)
def test_disabled_is_silent_not_loud(call) -> None:
    """`disabled` 는 수집기가 매 실행마다 마주치는 정상 데이터 상태다.

    예외로 만들면 삭제 요청 하나가 매일 도는 수집을 멈춘다.
    """
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    call(manifest)
    assert manifest["items"][RID]["publication_status"] == im.DISABLED
    assert manifest["items"][RID]["object_key"] == "images/asaks/abc.webp"


def test_replacement_swaps_atomically_and_stays_published() -> None:
    """업로드가 먼저, manifest 가 나중. 교체 도중에도 사진이 보인다."""
    manifest = seeded(im.ACTIVE)
    replace_with(manifest, RID, "def")
    assert im.is_published(manifest, RID)
    assert manifest["items"][RID]["object_key"] == "images/asaks/def.webp"


def test_replacement_retires_the_old_object_itself() -> None:
    """옛 키를 돌려주고 호출자가 나중에 넣게 하면 또 잃는다."""
    manifest = seeded(im.ACTIVE)
    replace_with(manifest, RID, "def")
    retired = manifest["retired_objects"]
    assert retired["images/asaks/abc.webp"]["unreferenced_since"] == "2026-08-20T12:00:00Z"
    assert retired["images/asaks/abc.webp"]["reason"] == "image_replaced"


def test_replacement_keeps_an_object_that_others_still_use() -> None:
    """여러 상품이 같은 사진을 공유한다. 하나가 바뀌었다고 객체가 노는 게 아니다."""
    manifest = seeded(im.ACTIVE)
    im.record_pending(
        manifest,
        "asaks:999:_",
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash="abc",
        width=560,
        height=420,
    )
    activate(manifest, "asaks:999:_")

    replace_with(manifest, RID, "def")

    assert "images/asaks/abc.webp" not in manifest.get("retired_objects", {})


def test_reusing_a_retired_hash_takes_it_off_the_queue() -> None:
    """되살아난 객체를 30일 뒤에 지우면 공개 중인 사진이 사라진다."""
    manifest = seeded(im.ACTIVE)
    replace_with(manifest, RID, "def")
    assert "images/asaks/abc.webp" in manifest["retired_objects"]

    replace_with(manifest, RID, "abc", now=NOW + timedelta(days=1))
    assert "images/asaks/abc.webp" not in manifest["retired_objects"]


def test_activation_requires_the_key_the_caller_verified() -> None:
    """조용히 무시하면 안 올린 주소가 공개된 채 아무도 모른다."""
    manifest = seeded(im.PENDING)
    with pytest.raises(ValueError):
        im.mark_active(manifest, RID, "images/asaks/somethingelse.webp")
    assert not im.is_published(manifest, RID)


# ---- 수집 실패가 공개를 내리지 않는다 -----------------------------------


def test_fetch_error_keeps_the_photo_visible() -> None:
    """일시적인 5xx 하나로 이미 잘 보이던 사진을 내리지 않는다."""
    manifest = seeded(im.ACTIVE)
    im.record_fetch_error(manifest, RID, "http_error")
    assert manifest["items"][RID]["last_fetch_status"] == im.FETCH_ERROR
    assert im.is_published(manifest, RID)


def test_fetch_success_clears_the_error() -> None:
    manifest = seeded(im.ACTIVE)
    im.record_fetch_error(manifest, RID, "http_error")
    im.record_fetch_success(manifest, RID)
    assert manifest["items"][RID]["last_fetch_status"] == im.FETCH_SUCCESS
    assert manifest["items"][RID]["last_error"] is None


# ---- 소멸과 복귀 -------------------------------------------------------


def test_missing_product_becomes_stale_not_disabled() -> None:
    """소멸에 disabled 를 쓰면 하루 품절에 사진이 영영 죽는다."""
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)
    item = manifest["items"][RID]
    assert item["publication_status"] == im.STALE
    assert item["missing_since"] == "2026-08-20T12:00:00Z"


def test_missing_since_is_not_refreshed_each_run() -> None:
    """매일 덮어쓰면 유예가 영원히 갱신되어 30일이 오지 않는다."""
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)
    im.mark_missing(manifest, RID, NOW + timedelta(days=5))
    assert manifest["items"][RID]["missing_since"] == "2026-08-20T12:00:00Z"


def test_returning_product_is_republished() -> None:
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)
    im.mark_seen(manifest, RID)
    assert im.is_published(manifest, RID)
    assert manifest["items"][RID]["missing_since"] is None


def test_missing_pending_keeps_its_status() -> None:
    """`pending` 을 `stale` 로 만들면 돌아왔을 때 `active` 로 올라가 404 가 난다."""
    manifest = seeded(im.PENDING)
    im.mark_missing(manifest, RID, NOW)
    assert manifest["items"][RID]["publication_status"] == im.PENDING


def test_missing_pending_still_gets_a_clock() -> None:
    """상태를 안 바꾼다고 시각까지 안 찍으면 GC 가 30일을 셀 수 없다."""
    manifest = seeded(im.PENDING)
    im.mark_missing(manifest, RID, NOW)
    assert manifest["items"][RID]["missing_since"] == "2026-08-20T12:00:00Z"


def test_missing_pending_clock_is_written_once() -> None:
    manifest = seeded(im.PENDING)
    im.mark_missing(manifest, RID, NOW)
    im.mark_missing(manifest, RID, NOW + timedelta(days=5))
    assert manifest["items"][RID]["missing_since"] == "2026-08-20T12:00:00Z"


def test_returning_pending_clears_the_clock_without_publishing() -> None:
    manifest = seeded(im.PENDING)
    im.mark_missing(manifest, RID, NOW)
    im.mark_seen(manifest, RID)
    assert manifest["items"][RID]["publication_status"] == im.PENDING
    assert manifest["items"][RID]["missing_since"] is None
    assert not im.is_published(manifest, RID)


def test_pending_never_becomes_active_through_disappearing() -> None:
    """이 왕복이 R2 에 없는 주소를 공개하던 경로다."""
    manifest = seeded(im.PENDING)
    im.reconcile(manifest, "asaks", [], NOW)
    im.reconcile(manifest, "asaks", [RID], NOW + timedelta(days=1))
    assert not im.is_published(manifest, RID)


# ---- disabled 는 편도 --------------------------------------------------


def test_disabled_is_never_revived_by_the_collector() -> None:
    """사람이 내린 것을 수집기가 되살리면 삭제 요청이 무의미해진다."""
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")

    im.mark_seen(manifest, RID)
    activate(manifest, RID)
    im.record_pending(
        manifest,
        RID,
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash="zzz",
        width=560,
        height=420,
    )

    assert manifest["items"][RID]["publication_status"] == im.DISABLED
    assert not im.is_published(manifest, RID)


def test_disabled_item_keeps_its_original_object_key() -> None:
    """되살리기 시도가 객체 키까지 바꿔버리면 어떤 파일을 지워야 할지 잃는다."""
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    im.record_pending(
        manifest,
        RID,
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash="zzz",
        width=560,
        height=420,
    )
    assert manifest["items"][RID]["object_key"] == "images/asaks/abc.webp"


def test_disabled_stays_missing_from_public_output() -> None:
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    assert im.public_url(manifest, RID, "https://images.korea-in-uae.com") is None


def test_disable_reason_survives_a_later_successful_fetch() -> None:
    """운영자 사유를 수집 필드에 쓰면 다음 수집 성공이 그것을 지운다.

    누가 왜 내렸는지 모르는 채로 disabled 만 남는다.
    """
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    im.record_fetch_success(manifest, RID)

    item = manifest["items"][RID]
    assert item["disabled_reason"] == "takedown_request"
    assert item["last_error"] is None


def test_replacement_does_not_revive_a_disabled_item() -> None:
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    replace_with(manifest, RID, "def")
    assert manifest["items"][RID]["publication_status"] == im.DISABLED
    assert manifest["items"][RID]["object_key"] == "images/asaks/abc.webp"


# ---- GC 참조 집합 ------------------------------------------------------


def test_active_objects_are_referenced() -> None:
    manifest = seeded(im.ACTIVE)
    assert "images/asaks/abc.webp" in im.referenced_object_keys(manifest, NOW)


def test_stale_within_grace_is_still_referenced() -> None:
    """active 만 세면 30일 유예가 하루도 동작하지 않는다."""
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)
    later = NOW + timedelta(days=29)
    assert "images/asaks/abc.webp" in im.referenced_object_keys(manifest, later)


def test_stale_past_grace_is_no_longer_referenced() -> None:
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)
    later = NOW + timedelta(days=31)
    assert "images/asaks/abc.webp" not in im.referenced_object_keys(manifest, later)


def test_pending_objects_are_protected() -> None:
    """`pending` 의 객체가 R2 에 없다고 단정할 수 없다.

    업로드·HEAD 는 끝났는데 저장 직전에 죽으면 객체는 있고 manifest 만
    `pending` 이다. 그때 보호하지 않으면 GC 가 활성화하려던 객체를 지우고,
    다음 실행이 죽은 주소를 공개한다.

    아직 없는 키를 보호해도 지킬 대상이 없어 비용이 0 이다. 반대는 실물이 지워진다.
    """
    manifest = seeded(im.PENDING)
    assert "images/asaks/abc.webp" in im.referenced_object_keys(manifest, NOW)


def test_missing_pending_is_protected_while_its_row_exists() -> None:
    """`pending` 의 보호는 행의 존재를 따른다. 30일이 지나도 행이 있으면 보호한다.

    행을 지우는 것은 GC 의 만료 정리이고, 그 뒤에야 객체가 수거 대상이 된다.
    순서를 뒤집어 객체를 먼저 지우면 같은 사고가 난다.
    """
    manifest = seeded(im.PENDING)
    im.mark_missing(manifest, RID, NOW)
    later = NOW + timedelta(days=31)
    assert "images/asaks/abc.webp" in im.referenced_object_keys(manifest, later)


def test_disabled_objects_are_not_protected() -> None:
    """takedown 은 객체를 지우려는 것이다. 보호하면 목적과 반대가 된다."""
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    assert im.referenced_object_keys(manifest, NOW) == set()


# ---- 차단 (takedown) ---------------------------------------------------


KEY = "images/asaks/abc.webp"


def shared_photo() -> dict:
    """두 상품이 같은 사진을 쓴다. asaks 는 590행이 575장을 공유한다."""
    manifest = seeded(im.ACTIVE)
    im.record_pending(
        manifest,
        "asaks:999:_",
        shop="asaks",
        source_key="https://cdn.shopify.com/a.jpg",
        content_hash="abc",
        width=560,
        height=420,
    )
    activate(manifest, "asaks:999:_")
    return manifest


def test_blocking_removes_the_photo_from_every_product_using_it() -> None:
    """rid 하나만 내리면 같은 사진이 다른 rid 를 통해 계속 공개된다.

    저작권 삭제 요청에 그걸로는 대응이 안 된다.
    """
    manifest = shared_photo()
    affected = im.block_object(manifest, KEY, "takedown_request", NOW)

    assert sorted(affected) == [RID, "asaks:999:_"]
    assert not im.is_published(manifest, RID)
    assert not im.is_published(manifest, "asaks:999:_")


def test_blocking_one_shop_leaves_other_shops_alone() -> None:
    """같은 사진을 파는 다른 매장은 키가 달라 영향이 없다."""
    manifest = seeded(im.ACTIVE)
    im.record_pending(
        manifest,
        "dkj:1:_",
        shop="dkj",
        source_key="https://dkjfooduae.ae/a.jpg",
        content_hash="abc",  # 같은 사진
        width=560,
        height=420,
    )
    activate(manifest, "dkj:1:_")

    im.block_object(manifest, KEY, "takedown_request", NOW)

    assert not im.is_published(manifest, RID)
    assert im.is_published(manifest, "dkj:1:_")
    # 판정 자체도 매장을 구분해야 한다. 해시가 같아도 키가 다르다.
    assert im.is_blocked(manifest, KEY)
    assert not im.is_blocked(manifest, "images/dkj/abc.webp")


def test_blocked_reason_is_recorded_on_each_product() -> None:
    manifest = shared_photo()
    im.block_object(manifest, KEY, "takedown_request", NOW)
    for rid in (RID, "asaks:999:_"):
        assert manifest["items"][rid]["disabled_reason"] == "takedown_request"
    assert manifest["blocked_objects"][KEY]["blocked_at"] == "2026-08-20T12:00:00Z"


def test_a_new_product_cannot_pull_a_blocked_photo_back_in() -> None:
    """차단 후 다른 상품이 같은 사진을 들고 나타나면 차단이 뚫린다."""
    manifest = seeded(im.ACTIVE)
    im.block_object(manifest, KEY, "takedown_request", NOW)

    pending_call(manifest, rid="asaks:777:_", content_hash="abc")

    assert "asaks:777:_" not in manifest["items"]


def test_replacement_cannot_swap_to_a_blocked_photo() -> None:
    """매장이 내려간 사진을 다시 올려도 우리 쪽에서 되살아나면 안 된다.

    아무 상품도 안 쓰던 키를 미리 차단해 둔 경우다. 그 rid 는 `disabled` 가
    아니라 `active` 이므로, 여기서 막지 않으면 차단된 사진으로 갈아탄다.
    """
    manifest = seeded(im.ACTIVE)
    im.block_object(manifest, "images/asaks/def.webp", "takedown_request", NOW)
    assert im.is_published(manifest, RID)  # 이 상품은 아직 정상이다

    replace_with(manifest, RID, "def")

    assert manifest["items"][RID]["object_key"] == KEY
    assert im.is_published(manifest, RID)


def test_blocked_objects_are_not_protected_from_deletion() -> None:
    """차단은 객체를 지우려는 것이다. GC 참조에 남으면 목적과 반대가 된다.

    따로 검사하지 않는다. `block_object` 가 그 키를 쓰는 rid 를 전부
    `disabled` 로 만들고, `disabled` 는 보호 대상이 아니다.
    """
    manifest = shared_photo()
    im.block_object(manifest, KEY, "takedown_request", NOW)
    assert KEY not in im.referenced_object_keys(manifest, NOW)


def test_blocking_skips_the_retirement_queue() -> None:
    """30일을 기다릴 일이 아니다. 호출자가 바로 R2 삭제와 캐시 purge 를 한다."""
    manifest = seeded(im.ACTIVE)
    replace_with(manifest, RID, "def")
    assert KEY in manifest["retired_objects"]

    im.block_object(manifest, KEY, "takedown_request", NOW)
    assert KEY not in manifest["retired_objects"]


def test_reconcile_does_not_revive_a_blocked_product() -> None:
    manifest = shared_photo()
    im.block_object(manifest, KEY, "takedown_request", NOW)
    im.reconcile(manifest, "asaks", [RID, "asaks:999:_"], NOW)
    assert not im.is_published(manifest, RID)


def test_block_survives_a_round_trip(tmp_path) -> None:
    """차단은 영구 기록이다. 저장·로드에서 사라지면 다음 실행이 되살린다."""
    path = tmp_path / "image-manifest.json"
    manifest = shared_photo()
    im.block_object(manifest, KEY, "takedown_request", NOW)
    im.save(path, manifest)

    reloaded, _ = im.load(path)
    assert im.is_blocked(reloaded, KEY)
    assert not im.is_published(reloaded, RID)


def test_reblocking_keeps_the_first_blocked_at() -> None:
    """매번 갱신하면 '언제 내렸는지' 가 사라진다. 차단은 영구 기록이다."""
    manifest = seeded(im.ACTIVE)
    im.block_object(manifest, KEY, "takedown_request", NOW)
    im.block_object(manifest, KEY, "takedown_request", NOW + timedelta(days=5))
    assert manifest["blocked_objects"][KEY]["blocked_at"] == "2026-08-20T12:00:00Z"


# ---- 매장 단위 대조 ----------------------------------------------------


def test_reconcile_marks_only_the_absent_ones() -> None:
    manifest = im.empty()
    for rid in ("asaks:1:_", "asaks:2:_"):
        im.record_pending(
            manifest,
            rid,
            shop="asaks",
            source_key="https://cdn.shopify.com/a.jpg",
            content_hash=rid,
            width=10,
            height=10,
        )
        activate(manifest, rid)

    im.reconcile(manifest, "asaks", ["asaks:1:_"], NOW)

    assert manifest["items"]["asaks:1:_"]["publication_status"] == im.ACTIVE
    assert manifest["items"]["asaks:2:_"]["publication_status"] == im.STALE


def test_reconcile_never_touches_another_shop() -> None:
    """한 매장 수집이 실패했다고 다른 매장 사진을 내리면 안 된다."""
    manifest = im.empty()
    im.record_pending(
        manifest,
        "dkj:9:_",
        shop="dkj",
        source_key="https://dkjfooduae.ae/a.jpg",
        content_hash="d9",
        width=10,
        height=10,
    )
    activate(manifest, "dkj:9:_")

    im.reconcile(manifest, "asaks", [], NOW)

    assert manifest["items"]["dkj:9:_"]["publication_status"] == im.ACTIVE


def test_reconcile_does_not_revive_disabled_items() -> None:
    manifest = seeded(im.ACTIVE)
    im.disable(manifest, RID, "takedown_request")
    im.reconcile(manifest, "asaks", [RID], NOW)
    assert manifest["items"][RID]["publication_status"] == im.DISABLED


# ---- 매장 관측과 fresh 기준 --------------------------------------------


def test_image_freshness_uses_a_weekly_yardstick() -> None:
    """이미지 점검은 주 1회다. 상품 데이터의 일 단위 기준을 쓰면 늘 stale 이 된다."""
    manifest = im.empty()
    im.record_shop_success(manifest, "asaks", NOW)

    assert im.shop_status(manifest, "asaks", NOW + timedelta(days=7)) == "fresh"
    assert im.shop_status(manifest, "asaks", NOW + timedelta(days=9)) == "stale"


def test_never_collected_shop_is_unavailable() -> None:
    assert im.shop_status(im.empty(), "asaks", NOW) == "unavailable"


def test_shop_error_keeps_the_last_success_time() -> None:
    """실패가 성공 시각을 지우면 언제부터 낡았는지 알 수 없다."""
    manifest = im.empty()
    im.record_shop_success(manifest, "asaks", NOW)
    im.record_shop_error(manifest, "asaks", "http_error", NOW + timedelta(days=1))
    assert manifest["shops"]["asaks"]["last_success_at"] == "2026-08-20T12:00:00Z"
    assert manifest["shops"]["asaks"]["last_error"] == "http_error"


def test_unchanged_content_updates_the_source_observation_only() -> None:
    manifest = im.empty()
    im.record_pending(
        manifest,
        RID,
        shop="hmart",
        source_key="https://hmart-uae.com/old.jpg",
        content_hash="abc",
        width=100,
        height=100,
    )
    im.mark_active(manifest, RID, "images/hmart/abc.webp")

    im.record_unchanged(
        manifest,
        RID,
        source_key="https://hmart-uae.com/new.jpg",
        width=560,
        height=420,
        etag='"new"',
        last_modified="Thu, 28 Aug 2026 00:00:00 GMT",
    )

    item = manifest["items"][RID]
    assert item["source_key"].endswith("/new.jpg")
    assert item["content_hash"] == "abc"
    assert item["object_key"] == "images/hmart/abc.webp"
    assert item["publication_status"] == im.ACTIVE
    assert item["etag"] == '"new"'


def test_unchanged_content_never_revives_a_disabled_item() -> None:
    manifest = im.empty()
    im.record_pending(
        manifest,
        RID,
        shop="hmart",
        source_key="https://hmart-uae.com/old.jpg",
        content_hash="abc",
        width=100,
        height=100,
    )
    im.disable(manifest, RID, "operator")

    im.record_unchanged(
        manifest,
        RID,
        source_key="https://hmart-uae.com/new.jpg",
        width=560,
        height=420,
        etag=None,
        last_modified=None,
    )

    assert manifest["items"][RID]["source_key"].endswith("/old.jpg")
    assert manifest["items"][RID]["publication_status"] == im.DISABLED


# ---- 저장 -------------------------------------------------------------


def test_save_is_atomic_and_leaves_no_temp_file(tmp_path) -> None:
    path = tmp_path / "image-manifest.json"
    manifest = seeded(im.ACTIVE)
    im.save(path, manifest)

    assert json.loads(path.read_text())["items"][RID]["content_hash"] == "abc"
    assert list(tmp_path.glob("*.tmp")) == []


def test_round_trip_preserves_state(tmp_path) -> None:
    path = tmp_path / "image-manifest.json"
    manifest = seeded(im.ACTIVE)
    im.mark_missing(manifest, RID, NOW)
    im.save(path, manifest)

    reloaded, _ = im.load(path)
    assert reloaded["items"][RID]["publication_status"] == im.STALE
    assert reloaded["items"][RID]["missing_since"] == "2026-08-20T12:00:00Z"


def test_load_of_missing_file_is_empty_not_an_error() -> None:
    from pathlib import Path

    manifest, token = im.load(Path("/nonexistent/image-manifest.json"))
    assert manifest["items"] == {} and manifest["shops"] == {}
    assert token == ""


# ---- 동시 저장 (읽고-고치고-쓰기 경합) ----------------------------------


def test_first_writer_wins_and_second_is_refused(tmp_path) -> None:
    """`replace()` 는 반쯤 저장되는 것만 막는다. 갱신 손실은 못 막는다."""
    path = tmp_path / "image-manifest.json"
    im.save(path, seeded(im.ACTIVE))

    a, token_a = im.load(path)
    b, token_b = im.load(path)
    assert token_a == token_b

    im.block_object(b, KEY, "takedown_request", NOW)
    im.save(path, b, expected=token_b)

    with pytest.raises(im.ConcurrentUpdate):
        im.save(path, a, expected=token_a)

    # 거절된 저장의 임시 파일이 남으면 안 된다. 성공 경로에서는 os.replace 가
    # 옮겨가므로, 정리 코드가 실제로 일하는 곳은 여기뿐이다.
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_stale_writer_cannot_erase_a_takedown(tmp_path) -> None:
    """차단 기록은 한 번 사라지면 복구할 근거가 없다."""
    path = tmp_path / "image-manifest.json"
    im.save(path, seeded(im.ACTIVE))

    stale_copy, stale_token = im.load(path)  # 차단 전 사본

    fresh, fresh_token = im.load(path)
    im.block_object(fresh, KEY, "takedown_request", NOW)
    im.save(path, fresh, expected=fresh_token)

    with pytest.raises(im.ConcurrentUpdate):
        im.save(path, stale_copy, expected=stale_token)

    reloaded, _ = im.load(path)
    assert im.is_blocked(reloaded, KEY)


def test_save_returns_a_token_usable_for_the_next_save(tmp_path) -> None:
    """반환을 안 하면 같은 프로세스의 두 번째 저장이 옛 지문 때문에 스스로 막힌다."""
    path = tmp_path / "image-manifest.json"
    manifest, token = im.load(path)
    token = im.save(path, manifest, expected=token)

    im.record_shop_success(manifest, "asaks", NOW)
    im.save(path, manifest, expected=token)  # 터지지 않아야 한다


def test_concurrent_saves_leave_valid_json(tmp_path) -> None:
    """임시 파일 이름이 고정이면 두 프로세스가 같은 파일에 섞여 쓴다.

    갱신 손실보다 나쁘다 — 깨진 파일이 남는다.
    """
    import threading

    path = tmp_path / "image-manifest.json"
    im.save(path, seeded(im.ACTIVE))

    def writer(tag: str) -> None:
        for _ in range(20):
            manifest, _ = im.load(path)
            im.record_shop_success(manifest, tag, NOW)
            try:
                im.save(path, manifest)  # 지문 검사 없이 경쟁시킨다
            except im.ConcurrentUpdate:
                pass

    threads = [threading.Thread(target=writer, args=(t,)) for t in ("asaks", "dkj")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    json.loads(path.read_text())  # 깨졌으면 여기서 터진다
    assert list(tmp_path.glob("*.tmp")) == []


def test_temp_file_names_are_unique(tmp_path, monkeypatch) -> None:
    """고유 임시 파일 이름을 경쟁 없이 확인한다.

    위의 동시 저장 테스트는 깨진 JSON 이 나오기를 기대하는 확률적 검사다.
    임시 파일 쓰기가 잠금 밖에 있고 manifest 가 작아 창이 좁아서, 러너가
    그 창을 못 밟으면 고정 이름을 놓친다. 실제로 CI 에서 이 가드가
    통과해버려 뮤테이션 검증이 빨갛게 떴다(로컬 재현 8회 중 2회).

    그래서 성질을 직접 단언한다. 저장할 때마다 임시 파일 이름이 달라야 한다.
    """
    path = tmp_path / "image-manifest.json"
    seen: list[str] = []
    real_dump = im.json.dump

    def spy(obj, handle, **kwargs):
        seen.append(handle.name)
        return real_dump(obj, handle, **kwargs)

    monkeypatch.setattr(im.json, "dump", spy)
    token = im.save(path, seeded(im.ACTIVE))
    im.save(path, seeded(im.ACTIVE), token)

    assert len(seen) == 2, "저장마다 임시 파일에 써야 한다"
    assert len(set(seen)) == 2, f"임시 파일 이름이 겹쳤다: {seen}"
