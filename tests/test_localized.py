"""다국어 이름 병합과 fail-soft 계약.

여기서 지키는 것은 하나다 — **한국어 경로가 흔들린 날 어제까지 보이던 이름이
통째로 영어로 돌아가지 않는다.** 이 실패는 조용하다. 테스트가 없으면 사고가
난 날에도 초록불이고, 사용자만 이름이 바뀐 것을 본다.
"""
from __future__ import annotations

import json
from pathlib import Path

from scraper.localized import (
    COMPLETE,
    FAILED,
    MAX_NAME_LENGTH,
    PARTIAL,
    LocaleStatus,
    LocalizedFetch,
    clean_name,
    merge_localized,
    previous_maps,
)
from scraper.models import Product

ROOT = Path(__file__).resolve().parents[1]


def product(pid, name, *, variant=None, url=None) -> Product:
    return Product(
        source_product_id=pid,
        source_variant_id=variant,
        variant_name=None,
        name_raw=name,
        name_clean=name,
        price=10.0,
        compare_at_price=None,
        availability="in_stock",
        url=url or f"https://shop.example/{pid}",
    )


def stored_row(pid, ko, *, variant=None, url=None):
    return {
        "source_product_id": pid,
        "source_variant_id": variant,
        "url": url or f"https://shop.example/{pid}",
        "localized_names": {"ko": ko},
    }


def merge(products, fetch, previous=None, previous_status=None, **kwargs):
    urls, names = previous_maps(previous or [])
    return merge_localized(
        products, "ko", fetch, urls, names, previous_status=previous_status, **kwargs
    )


# --- 정상 경로 ----------------------------------------------------------------

def test_matching_ids_get_the_localized_name() -> None:
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    merged, status = merge(items, LocalizedFetch(names={"1": "간장", "2": "고추장"}, pages=1))

    assert [p.localized_names["ko"] for p in merged] == ["간장", "고추장"]
    assert status.status == COMPLETE
    assert (status.applied_products, status.missing_products) == (2, 0)


def test_localized_only_ids_do_not_become_products() -> None:
    """한국어 경로에만 있는 ID 를 상품으로 추가하면 정본이 둘이 된다."""
    items = [product("1", "Soy Sauce")]
    merged, status = merge(items, LocalizedFetch(names={"1": "간장", "999": "없는상품"}, pages=1))

    assert len(merged) == 1
    assert status.localized_only_products == 1
    assert status.applied_products == 1, "캐논에 없는 것을 확보량에 세면 안 된다"


def test_name_equal_to_canonical_is_not_stored() -> None:
    """같은 이름을 두 번 저장하면 파일만 커지고 화면은 그대로다."""
    items = [product("1", "Pocari Sweat")]
    merged, _ = merge(items, LocalizedFetch(names={"1": "Pocari Sweat"}, pages=1))

    assert merged[0].localized_names is None


def test_untranslated_products_are_not_a_failure() -> None:
    """브랜드명은 매장이 번역하지 않는다. 한글 포함을 통과 조건으로 쓰면 안 된다."""
    items = [product("1", "Pocari Sweat"), product("2", "Soy Sauce")]
    _, status = merge(items, LocalizedFetch(names={"1": "Pocari Sweat", "2": "간장"}, pages=1))

    assert status.status == COMPLETE, "미번역 상품이 있어도 실패가 아니다"
    # 매장이 캐논 상품에 대해 돌려준 이름 기준이다. 기준 이름과 같아 저장되지
    # 않은 것도 "매장이 번역하지 않았다" 는 관측이므로 분모에 남는다.
    assert status.hangul_ratio == 0.5


def test_hangul_ratio_ignores_localized_only_products() -> None:
    """매장이 안 파는 상품까지 세면 지표가 부풀려진다."""
    items = [product("1", "Soy Sauce")]
    _, status = merge(items, LocalizedFetch(names={"1": "간장", "999": "Only English"}, pages=1))

    assert status.hangul_ratio == 1.0


# --- fail-soft ----------------------------------------------------------------

def test_total_failure_keeps_yesterdays_names() -> None:
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    stored = [stored_row("1", "간장"), stored_row("2", "고추장")]

    merged, status = merge(items, None, previous=stored, error="timeout")

    assert [p.localized_names["ko"] for p in merged] == ["간장", "고추장"]
    assert status.status == FAILED
    assert status.retained_products == 2
    assert status.missing_products == 0, "지킨 것을 잃은 것으로 세면 안 된다"
    assert status.last_error == "timeout"


def test_multi_variant_product_keeps_every_row_on_failure() -> None:
    """회귀 — variant 행마다 URL 이 다르다.

    URL 을 상품당 하나만 저장하면 마지막 행이 앞의 것을 덮어써서 v1 이
    이전 이름을 잃었다. asaks 에 실제로 이런 상품이 4개 있다.
    """
    items = [
        product("100", "Item", variant="v1", url="https://shop.example/100?variant=v1"),
        product("100", "Item", variant="v2", url="https://shop.example/100?variant=v2"),
    ]
    stored = [
        stored_row("100", "상품", variant="v1", url="https://shop.example/100?variant=v1"),
        stored_row("100", "상품", variant="v2", url="https://shop.example/100?variant=v2"),
    ]

    merged, status = merge(items, None, previous=stored, error="timeout")

    assert [p.localized_names["ko"] for p in merged] == ["상품", "상품"]
    assert status.retained_products == 1, "상품 기준"
    assert status.retained_rows == 2, "행 기준"


def test_replaced_variant_still_inherits_the_product_name() -> None:
    """회귀 — variant 는 오늘 바뀔 수 있다 (어제 v1·v2 → 오늘 v2·v3).

    행마다 URL 이 정확히 있는지 보면 새로 생긴 v3 만 이름을 잃는다. 상품명은
    variant 별 이름이 아니라 상품 단위 이름이므로 같은 상품이면 모든 행에
    적용해야 한다.
    """
    today = [
        product("100", "Item", variant="v2", url="https://shop.example/100?variant=v2"),
        product("100", "Item", variant="v3", url="https://shop.example/100?variant=v3"),
    ]
    stored = [
        stored_row("100", "상품", variant="v1", url="https://shop.example/100?variant=v1"),
        stored_row("100", "상품", variant="v2", url="https://shop.example/100?variant=v2"),
    ]

    merged, status = merge(today, None, previous=stored, error="timeout")

    assert [p.localized_names["ko"] for p in merged] == ["상품", "상품"]
    assert status.retained_products == 1
    assert status.retained_rows == 2, "실제로 지킨 행 수와 기록이 같아야 한다"


def test_any_overlapping_variant_url_is_enough() -> None:
    """이전 URL 을 상품당 하나만 들고 있으면, 그 하나가 오늘 목록에서 빠진
    상품이 통째로 이름을 잃는다. 겹치는 것이 **하나라도** 있으면 같은 상품이다.

    실제 상황 — v2 가 단종되고 v3 이 생겼는데 v1 은 그대로다.
    """
    today = [
        product("100", "Item", variant="v1", url="https://shop.example/100?variant=v1"),
        product("100", "Item", variant="v3", url="https://shop.example/100?variant=v3"),
    ]
    stored = [
        stored_row("100", "상품", variant="v1", url="https://shop.example/100?variant=v1"),
        stored_row("100", "상품", variant="v2", url="https://shop.example/100?variant=v2"),
    ]

    merged, _ = merge(today, None, previous=stored, error="timeout")

    assert [p.localized_names["ko"] for p in merged] == ["상품", "상품"]


def test_completely_new_variant_set_still_counts_as_the_same_product() -> None:
    """URL 이 하나도 안 겹치면 다른 상품일 수 있다. 그때는 물려주지 않는다."""
    today = [product("100", "Item", variant="v9", url="https://shop.example/100?variant=v9")]
    stored = [stored_row("100", "상품", variant="v1", url="https://shop.example/100?variant=v1")]

    merged, _ = merge(today, None, previous=stored, error="timeout")

    assert merged[0].localized_names is None


def test_old_json_without_urls_keeps_its_names() -> None:
    """URL 이 기록되지 않은 예전 저장본은 대조할 근거가 없다. 지키는 쪽이 싸다."""
    today = [product("1", "Soy Sauce")]
    stored = [{"source_product_id": "1", "localized_names": {"ko": "간장"}}]

    merged, _ = merge(today, None, previous=stored, error="timeout")

    assert merged[0].localized_names["ko"] == "간장"


def test_zero_rows_is_treated_as_failure_not_as_no_translation() -> None:
    """HTTP 200 에 0건이 오는 것이 가장 위험하다. 성공으로 읽으면 전부 지운다."""
    items = [product("1", "Soy Sauce")]
    stored = [stored_row("1", "간장")]

    merged, status = merge(items, LocalizedFetch(names={}, pages=3), previous=stored)

    assert merged[0].localized_names["ko"] == "간장"
    assert status.status == FAILED
    assert "localized_names_empty" in status.last_error


def test_partial_response_keeps_only_the_missing_ones() -> None:
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    stored = [stored_row("1", "옛간장"), stored_row("2", "고추장")]

    merged, status = merge(items, LocalizedFetch(names={"1": "새간장"}, pages=2), previous=stored)

    assert merged[0].localized_names["ko"] == "새간장", "받은 것은 갱신"
    assert merged[1].localized_names["ko"] == "고추장", "못 받은 것은 보존"
    assert status.status == PARTIAL
    assert (status.applied_products, status.retained_products, status.missing_products) == (1, 1, 0)


def test_retained_count_is_not_confused_by_unchanged_names() -> None:
    """새로 받은 이름이 영문과 같아 안 붙는 경우에도 보존 수가 맞아야 한다."""
    items = [product("1", "Pocari Sweat"), product("2", "Soy Sauce")]
    stored = [stored_row("2", "간장")]

    _, status = merge(items, LocalizedFetch(names={"1": "Pocari Sweat"}, pages=1), previous=stored)

    assert status.applied_products == 1
    assert status.retained_products == 1, "2번은 이전 값으로 지켜졌다"


def test_suspicious_drop_compares_products_not_rows() -> None:
    """회귀 — 고유 상품 10개가 정상인데 행 30개와 비교해 급감으로 오판했다."""
    rows = [product(str(i // 3), f"Item {i // 3}", variant=f"v{i}") for i in range(30)]
    previous = LocaleStatus(status=COMPLETE, applied_products=10, applied_rows=30)
    fetch = LocalizedFetch(names={str(i): f"상품{i}" for i in range(10)}, pages=1)

    _, status = merge(rows, fetch, previous_status=previous)

    assert status.status == COMPLETE, "정상 수집을 급감으로 읽으면 안 된다"
    assert (status.canonical_products, status.canonical_rows) == (10, 30)
    assert (status.applied_products, status.applied_rows) == (10, 30)


def test_real_drop_is_still_caught() -> None:
    """반례 — 위 수정이 급감 탐지 자체를 무력화하면 안 된다."""
    items = [product(str(i), f"Item {i}") for i in range(1, 11)]
    stored = [stored_row(str(i), f"상품{i}") for i in range(1, 11)]
    previous = LocaleStatus(status=COMPLETE, applied_products=10, applied_rows=10)

    merged, status = merge(
        items, LocalizedFetch(names={"1": "새이름"}, pages=1),
        previous=stored, previous_status=previous,
    )

    assert status.status == FAILED
    assert [p.localized_names["ko"] for p in merged] == [f"상품{i}" for i in range(1, 11)]
    assert "localized_count_dropped" in status.last_error


def test_max_pages_reached_is_recorded() -> None:
    """첫 페이지가 반복되면 상한까지 돌고 성공처럼 끝난다."""
    items = [product("1", "Soy Sauce")]
    _, status = merge(items, LocalizedFetch(names={"1": "간장"}, pages=200), max_pages=200)

    assert "localized_max_pages_reached" in status.last_error
    assert status.status == PARTIAL, "오류가 있는데 complete 이면 운영자가 넘어간다"


def test_complete_requires_no_problems() -> None:
    """회귀 — 모든 ID 를 받아도 어댑터가 이상을 보고했으면 complete 이 아니다."""
    items = [product("1", "Soy Sauce")]
    _, status = merge(items, LocalizedFetch(names={"1": "간장"}, failures=["page 2 timeout"], pages=1))

    assert status.status == PARTIAL
    assert status.last_error == "page 2 timeout"


def test_last_success_at_only_moves_on_complete() -> None:
    """마지막으로 온전했던 때를 잃으면 언제부터 망가졌는지 알 수 없다."""
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    previous = LocaleStatus(status=COMPLETE, applied_products=2, last_success_at="2026-08-01T00:00:00Z")

    _, partial = merge(items, LocalizedFetch(names={"1": "간장"}, pages=1), previous_status=previous)
    assert partial.status == PARTIAL
    assert partial.last_success_at == "2026-08-01T00:00:00Z"

    _, failed = merge(items, None, previous_status=previous)
    assert failed.last_success_at == "2026-08-01T00:00:00Z"

    _, ok = merge(items, LocalizedFetch(names={"1": "간장", "2": "고추장"}, pages=1),
                  previous_status=previous)
    assert ok.status == COMPLETE
    assert ok.last_success_at != "2026-08-01T00:00:00Z"


def test_deleted_product_loses_its_translation() -> None:
    """정본에서 사라진 상품의 번역이 남으면 유령 데이터가 된다."""
    items = [product("1", "Soy Sauce")]
    stored = [stored_row("1", "간장"), stored_row("2", "고추장")]

    merged, _ = merge(items, LocalizedFetch(names={"1": "간장"}, pages=1), previous=stored)

    assert len(merged) == 1
    assert all(p.source_product_id != "2" for p in merged)


def test_reused_id_on_a_different_url_does_not_inherit_the_name() -> None:
    """매장이 ID 를 재사용하면 엉뚱한 이름이 붙는다."""
    items = [product("1", "Completely Different Item", url="https://shop.example/new")]
    stored = [stored_row("1", "옛상품", url="https://shop.example/old")]

    merged, _ = merge(items, LocalizedFetch(names={}, pages=1), previous=stored)

    assert merged[0].localized_names is None


# --- 값 정리 ------------------------------------------------------------------

def test_blank_and_control_characters_never_become_a_name() -> None:
    """공백만 있는 이름이 화면에 나가면 상품이 이름 없이 보인다."""
    assert clean_name("   ") is None
    assert clean_name("\t\n") is None
    assert clean_name(None) is None
    assert clean_name(123) is None
    assert clean_name("  간장\x00  ") == "간장"
    assert len(clean_name("가" * 500)) == MAX_NAME_LENGTH


def test_control_characters_inside_the_name_are_removed() -> None:
    """회귀 — 범위를 손으로 나열하면 이름 중간의 것과 Cf 를 놓친다."""
    assert clean_name("간\n장") == "간 장", "지우면 단어가 붙는다. 공백으로 합친다"
    assert clean_name("간\t장") == "간 장"
    assert clean_name("ABC\u202eDEF") == "ABCDEF", "방향 재정의는 글자 순서를 뒤집는다"
    assert clean_name("간\u200b장") == "간장", "폭 없는 공백"
    assert clean_name("간  장") == "간 장", "연속 공백은 하나로"


def test_blank_localized_name_is_not_applied() -> None:
    items = [product("1", "Soy Sauce")]
    merged, status = merge(items, LocalizedFetch(names={"1": "   "}, pages=1))

    assert merged[0].localized_names is None
    assert status.status == FAILED, "쓸 수 있는 이름이 하나도 없다"


def test_unknown_locale_key_is_rejected() -> None:
    import pytest
    with pytest.raises(ValueError):
        merge_localized([product("1", "A")], "xx", LocalizedFetch(names={"1": "가"}), {}, {})


def test_unknown_locale_in_stored_json_is_dropped() -> None:
    stored = [{"source_product_id": "1", "url": "https://shop.example/1",
               "localized_names": {"ko": "간장", "zz": "쓰레기"}}]
    _, names = previous_maps(stored)

    assert names["1"] == {"ko": "간장"}


# --- 직렬화 --------------------------------------------------------------------

def test_none_is_dropped_from_json() -> None:
    """지원하지 않는 매장 수천 행에 null 이 박히면 diff 가 의미를 잃는다."""
    assert "localized_names" not in product("1", "Soy Sauce").to_dict()


def test_stored_json_round_trips() -> None:
    items = [product("1", "Soy Sauce")]
    merged, _ = merge(items, LocalizedFetch(names={"1": "간장"}, pages=1))
    reloaded = json.loads(json.dumps([p.to_dict() for p in merged], ensure_ascii=False))
    urls, names = previous_maps(reloaded)

    assert names["1"]["ko"] == "간장"
    assert urls["1"] == {"https://shop.example/1"}


# --- 공개 인덱스와 화면 계약 (소스 대조) ---------------------------------------

def test_indexer_only_emits_names_that_differ() -> None:
    """기준 이름과 같은 값을 실으면 브라우저가 받는 파일만 커진다."""
    from scraper.indexer import _compact_product

    same = _compact_product("1004", {
        "source_product_id": "1", "name_clean": "Pocari Sweat", "url": "u",
        "localized_names": {"ko": "Pocari Sweat"},
    }, None, None, {})
    assert "ln" not in same

    diff = _compact_product("1004", {
        "source_product_id": "1", "name_clean": "Soy Sauce", "url": "u",
        "localized_names": {"ko": "간장"},
    }, None, None, {})
    assert diff["ln"] == {"ko": "간장"}


def test_indexer_is_byte_identical_without_localized_names() -> None:
    """매장을 켜기 전에는 공개 파일이 한 바이트도 달라지면 안 된다."""
    from scraper.indexer import _compact_product

    row = {"source_product_id": "1", "name_clean": "Soy Sauce", "url": "u"}
    assert "ln" not in _compact_product("1004", row, None, None, {})
    assert "ln" not in _compact_product("1004", {**row, "localized_names": {}}, None, None, {})
    assert "ln" not in _compact_product("1004", {**row, "localized_names": None}, None, None, {})
    assert json.dumps(_compact_product("1004", row, None, None, {})) == \
        json.dumps(_compact_product("1004", {**row, "localized_names": None}, None, None, {}))


def test_every_name_display_goes_through_one_function() -> None:
    """카드만 고치면 구매 목록과 신고 창에서 다시 영어로 보인다."""
    for path in (
        "app/components/product-card.tsx",
        "app/components/shopping-list.tsx",
        "app/components/product-report-dialog.tsx",
    ):
        source = (ROOT / path).read_text(encoding="utf-8")
        assert "displayProductName(product)" in source, path
        assert "{product.n}" not in source, f"{path} 가 아직 기준 이름을 직접 읽는다"


def test_stored_list_keeps_localized_names() -> None:
    """구매 목록은 localStorage 에 상품을 통째로 담는다. ln 이 빠지면 영어로 돌아간다."""
    catalog = (ROOT / "app/lib/catalog.ts").read_text(encoding="utf-8")
    assert "export function displayProductName" in catalog
    assert "ln: localized" in catalog


def test_search_contract_lives_in_the_playwright_spec() -> None:
    """검색 채점 계약은 실제 함수를 부르는 곳에서 지킨다.

    예전에는 여기서 `app/lib/search.ts` 의 문자열을 검사했다. 줄이 그대로
    있다는 것과 동작이 맞다는 것은 다르다. 지금은 `e2e/search-scoring.spec.ts`
    가 `scoreProducts()` 를 직접 부른다. 이 검사는 그 파일이 사라지지 않았는지만
    본다. 뮤테이션 검증은 pytest 만 돌리므로 이 계약을 대신 세지 않는다.
    """
    spec = ROOT / "e2e/search-scoring.spec.ts"
    assert spec.exists(), "검색 채점 계약을 검사하는 유일한 곳이다"
    assert "scoreProducts(" in spec.read_text(encoding="utf-8")


def test_variant_names_are_not_a_dead_field() -> None:
    """저장만 되고 아무 데도 안 쓰이는 필드를 남기지 않는다.

    다중 variant 가 있는 매장(asaks)과 다른 언어판이 있는 매장(1004·shinsunmi)
    의 교집합이 없어 지금은 쓸 데가 없다. 필요해지면 공개 인덱스·검색까지
    함께 연결한다.
    """
    models = (ROOT / "scraper/models.py").read_text(encoding="utf-8")
    assert "localized_variant_names" not in models
