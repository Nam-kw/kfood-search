"""다국어 이름 병합과 fail-soft 계약.

여기서 지키는 것은 하나다 — **한국어 경로가 흔들린 날 어제까지 보이던 이름이
통째로 영어로 돌아가지 않는다.** 이 실패는 조용하다. 테스트가 없으면 사고가
난 날에도 초록불이고, 사용자만 이름이 바뀐 것을 본다.
"""
from __future__ import annotations

import json

from scraper.localized import (
    COMPLETE,
    FAILED,
    PARTIAL,
    LocaleStatus,
    LocalizedFetch,
    merge_localized,
    previous_maps,
)
from scraper.models import Product


def product(pid: str, name: str, *, variant: str | None = None, url: str | None = None) -> Product:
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


def merge(products, fetch, previous=None, previous_status=None, **kwargs):
    by_id, by_variant = previous_maps(previous or [])
    return merge_localized(
        products, "ko", fetch, by_id, by_variant,
        previous_status=previous_status, **kwargs
    )


# --- 정상 경로 ----------------------------------------------------------------

def test_matching_ids_get_the_localized_name() -> None:
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    merged, status = merge(items, LocalizedFetch(names={"1": "간장", "2": "고추장"}, pages=1))

    assert [p.localized_names["ko"] for p in merged] == ["간장", "고추장"]
    assert status.status == COMPLETE
    assert (status.matched_count, status.missing_count) == (2, 0)


def test_localized_only_ids_do_not_become_products() -> None:
    """한국어 경로에만 있는 ID 를 상품으로 추가하면 정본이 둘이 된다."""
    items = [product("1", "Soy Sauce")]
    merged, status = merge(items, LocalizedFetch(names={"1": "간장", "999": "없는상품"}, pages=1))

    assert len(merged) == 1
    assert status.localized_only_count == 1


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
    assert status.hangul_ratio == 0.5, "관측 지표로만 남긴다"


# --- fail-soft ----------------------------------------------------------------

def test_total_failure_keeps_yesterdays_names() -> None:
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    stored = [
        {"source_product_id": "1", "url": "https://shop.example/1", "localized_names": {"ko": "간장"}},
        {"source_product_id": "2", "url": "https://shop.example/2", "localized_names": {"ko": "고추장"}},
    ]

    merged, status = merge(items, None, previous=stored, error="timeout")

    assert [p.localized_names["ko"] for p in merged] == ["간장", "고추장"]
    assert status.status == FAILED
    assert status.retained_count == 2
    assert status.last_error == "timeout"


def test_zero_rows_is_treated_as_failure_not_as_no_translation() -> None:
    """HTTP 200 에 0건이 오는 것이 가장 위험하다. 성공으로 읽으면 전부 지운다."""
    items = [product("1", "Soy Sauce")]
    stored = [{"source_product_id": "1", "url": "https://shop.example/1",
               "localized_names": {"ko": "간장"}}]

    merged, status = merge(items, LocalizedFetch(names={}, pages=3), previous=stored)

    assert merged[0].localized_names["ko"] == "간장"
    assert status.status == FAILED
    assert "localized_names_empty" in status.last_error


def test_partial_response_keeps_only_the_missing_ones() -> None:
    items = [product("1", "Soy Sauce"), product("2", "Hot Pepper Paste")]
    stored = [
        {"source_product_id": "1", "url": "https://shop.example/1", "localized_names": {"ko": "옛간장"}},
        {"source_product_id": "2", "url": "https://shop.example/2", "localized_names": {"ko": "고추장"}},
    ]

    merged, status = merge(items, LocalizedFetch(names={"1": "새간장"}, pages=2), previous=stored)

    assert merged[0].localized_names["ko"] == "새간장", "받은 것은 갱신"
    assert merged[1].localized_names["ko"] == "고추장", "못 받은 것은 보존"
    assert status.status == PARTIAL
    assert (status.matched_count, status.retained_count, status.missing_count) == (1, 1, 1)


def test_suspicious_drop_is_treated_as_failure() -> None:
    """절반 아래로 떨어지면 매장 사고일 가능성이 높다. 지우지 않는다."""
    items = [product(str(i), f"Item {i}") for i in range(1, 11)]
    stored = [{"source_product_id": str(i), "url": f"https://shop.example/{i}",
               "localized_names": {"ko": f"상품{i}"}} for i in range(1, 11)]
    previous = LocaleStatus(status=COMPLETE, matched_count=10)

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


def test_deleted_product_loses_its_translation() -> None:
    """정본에서 사라진 상품의 번역이 남으면 유령 데이터가 된다."""
    items = [product("1", "Soy Sauce")]
    stored = [
        {"source_product_id": "1", "url": "https://shop.example/1", "localized_names": {"ko": "간장"}},
        {"source_product_id": "2", "url": "https://shop.example/2", "localized_names": {"ko": "고추장"}},
    ]

    merged, _ = merge(items, LocalizedFetch(names={"1": "간장"}, pages=1), previous=stored)

    assert len(merged) == 1
    assert all(p.source_product_id != "2" for p in merged)


def test_reused_id_on_a_different_url_does_not_inherit_the_name() -> None:
    """매장이 ID 를 재사용하면 엉뚱한 이름이 붙는다."""
    items = [product("1", "Completely Different Item", url="https://shop.example/new")]
    stored = [{"source_product_id": "1", "url": "https://shop.example/old",
               "localized_names": {"ko": "옛상품"}}]

    merged, _ = merge(items, LocalizedFetch(names={}, pages=1), previous=stored)

    assert merged[0].localized_names is None


# --- variant ------------------------------------------------------------------

def test_variant_names_do_not_get_swapped() -> None:
    """1004 에는 지금 다중 variant 가 없지만 ASAK 에는 4개짜리가 있다."""
    items = [
        product("7394004336826", "HARIBO Shoes", variant="42567730004154"),
        product("7394004336826", "HARIBO Shoes", variant="42567730036922"),
    ]
    fetch = LocalizedFetch(
        names={"7394004336826": "하리보 신발"},
        variant_names={"42567730004154": "170", "42567730036922": "180"},
        pages=1,
    )

    merged, _ = merge(items, fetch)

    assert merged[0].localized_variant_names["ko"] == "170"
    assert merged[1].localized_variant_names["ko"] == "180"


def test_unknown_variant_id_is_not_guessed() -> None:
    items = [product("1", "Item", variant="v-real")]
    fetch = LocalizedFetch(names={"1": "상품"}, variant_names={"v-other": "옵션"}, pages=1)

    merged, _ = merge(items, fetch)

    assert merged[0].localized_variant_names is None


# --- 직렬화 --------------------------------------------------------------------

def test_none_is_dropped_from_json() -> None:
    """지원하지 않는 매장 수천 행에 null 이 박히면 diff 가 의미를 잃는다."""
    payload = product("1", "Soy Sauce").to_dict()

    assert "localized_names" not in payload
    assert "localized_variant_names" not in payload


def test_stored_json_round_trips() -> None:
    items = [product("1", "Soy Sauce")]
    merged, _ = merge(items, LocalizedFetch(names={"1": "간장"}, pages=1))
    rows = [p.to_dict() for p in merged]

    reloaded = json.loads(json.dumps(rows, ensure_ascii=False))
    by_id, _ = previous_maps(reloaded)

    assert by_id["1"]["ko"] == "간장"


def test_url_marker_never_reaches_the_product() -> None:
    """보존 판정용 내부 키가 상품에 새어 나가면 안 된다."""
    items = [product("1", "Soy Sauce")]
    stored = [{"source_product_id": "1", "url": "https://shop.example/1",
               "localized_names": {"ko": "간장"}}]

    merged, _ = merge(items, LocalizedFetch(names={}, pages=1), previous=stored)

    assert set(merged[0].localized_names) == {"ko"}
    assert "__url__" not in json.dumps(merged[0].to_dict())


# --- 공개 인덱스와 화면 계약 (소스 대조) ---------------------------------------

from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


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
    import json
    from scraper.indexer import _compact_product

    row = {"source_product_id": "1", "name_clean": "Soy Sauce", "url": "u"}
    assert "ln" not in _compact_product("1004", row, None, None, {})
    assert "ln" not in _compact_product("1004", {**row, "localized_names": {}}, None, None, {})
    assert "ln" not in _compact_product("1004", {**row, "localized_names": None}, None, None, {})
    # 직렬화 결과까지 같은지 본다. 키 순서가 달라져도 diff 가 난다.
    assert json.dumps(_compact_product("1004", row, None, None, {}), sort_keys=False) == \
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
    assert "ln: localizedNames(value.ln)" in catalog
    assert "export function displayProductName" in catalog


def test_search_takes_the_best_name_not_the_sum() -> None:
    """합산하면 두 이름에 다 걸린 상품이 부당하게 위로 간다."""
    search = (ROOT / "app/lib/search.ts").read_text(encoding="utf-8")
    assert "if (alt > score) score = alt;" in search
    assert "score += nameScore" not in search
    # 가산점·감점은 이름 루프 밖에 한 번만 있어야 한다.
    assert search.count("score -= 500") == 1
    assert search.count("score += 12") == 1
