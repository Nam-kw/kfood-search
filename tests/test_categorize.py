from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scraper.categorize import (
    SHOPIFY_SHOPS,
    Rules,
    classify,
    signal_fields,
)

ROOT = Path(__file__).resolve().parents[1]
RULES = Rules.load(ROOT / "config/category_rules.json")


def product(**kwargs):
    base = {"source_product_id": "1", "url": "https://example.test/p", "name_clean": "테스트 상품"}
    base.update(kwargs)
    return base


# --- 불변식 ---------------------------------------------------------------

def test_primary_category_is_null_or_exactly_one():
    for shop, item in (
        ("dkj", product(source_categories=["면류"])),
        ("dkj", product(source_categories=["김치/반찬/국/전/튀김/김밥/죽"])),
        ("dkj", product(source_categories=["존재하지않는라벨"])),
        ("dkj", product()),
    ):
        result = classify(item, shop, RULES)
        assert result.primary_category is None or isinstance(result.primary_category, str)
        assert len(result.candidates) != 1 or result.candidates[0] is not None


def test_review_always_clears_primary_category():
    result = classify(product(source_categories=["Snacks", "Beverages"]), "dkj", RULES)
    assert result.confidence == "review"
    assert result.primary_category is None


@pytest.mark.parametrize(
    "reason,item,expected_candidates",
    [
        ("conflicting_specific", product(source_categories=["Snacks", "Beverages"]), 2),
        ("unresolved_broad", product(source_categories=["Munch & Sip"], name_clean="양말"), 2),
        ("no_matching_rule", product(source_categories=["듣도보도못한라벨"], name_clean="???"), 0),
        ("no_signal", product(name_clean="???"), 0),
    ],
)
def test_candidate_count_follows_review_reason(reason, item, expected_candidates):
    """공통 계약은 primary=null 까지. 후보 수는 사유마다 다르다."""
    result = classify(item, "dkj", RULES)
    assert result.confidence == "review"
    assert result.category_review_reason == reason
    if expected_candidates == 0:
        assert result.candidates == []
    else:
        assert len(result.candidates) >= expected_candidates


# --- 근거 계산 ------------------------------------------------------------

def test_agreeing_signals_are_consensus_not_conflict():
    """세 신호가 같은 카테고리를 가리키면 high 다."""
    result = classify(
        product(source_product_type="Instant Ramyun",
                source_tags=["Ramyun & Instant Noodles"],
                source_collections=["Instant Noodles"]),
        "1004", RULES,
    )
    assert result.confidence == "high"
    assert result.primary_category == "noodles"


def test_shopify_derived_field_is_not_independent_evidence():
    assert DERIVED not in signal_fields("asaks")
    assert DERIVED not in signal_fields("1004")
    assert DERIVED in signal_fields("dkj")
    for shop in SHOPIFY_SHOPS:
        result = classify(
            product(source_product_type="Snacks", source_categories=["Beverages"]), shop, RULES
        )
        assert result.confidence == "high", "파생 필드가 충돌을 만들면 안 된다"
        assert result.primary_category == "snacks-bakery-desserts"
        assert any(i.reason == "shopify_derived" for i in result.ignored)


DERIVED = "source_categories"


def test_broad_signal_is_not_forced_by_field_order():
    """Munch & Sip 이 product_type 에서 왔다는 이유로 하나를 고르지 않는다."""
    result = classify(
        product(source_product_type="Munch & Sip", name_clean="Unrelated Item"), "1004", RULES
    )
    assert result.confidence == "review"
    assert result.category_review_reason == "unresolved_broad"
    assert set(result.candidates) == {"snacks-bakery-desserts", "beverages"}


def test_broad_signal_narrowed_by_name_is_medium():
    result = classify(
        product(source_product_type="Munch & Sip", name_clean="빙그레 바나나 우유 juice"),
        "1004", RULES,
    )
    assert result.confidence == "medium"
    assert result.primary_category == "beverages"


def test_name_only_match_is_low():
    result = classify(product(name_clean="농심 신라면 5개입"), "dkj", RULES)
    assert result.confidence == "low"
    assert result.primary_category == "noodles"


# --- 속성 분리 ------------------------------------------------------------

def test_storage_does_not_leak_into_category():
    result = classify(product(source_categories=["Frozen"], name_clean="???"), "dkj", RULES)
    assert result.storage == "frozen"
    assert result.primary_category is None
    assert all(e.specificity != "specific" for e in result.evidence)


def test_compound_label_splits_storage_from_category():
    result = classify(product(source_categories=["Bakery (Frozen)"]), "dkj", RULES)
    assert result.primary_category == "snacks-bakery-desserts"
    assert result.storage == "frozen"


def test_compound_non_halal_suffix_is_detected():
    result = classify(product(source_categories=["Instant & Ready Meals Non-Halal"]), "dkj", RULES)
    assert result.halal_status == "non_halal"
    assert result.primary_category == "ready-meals"
    assert result.confidence == "high"


def test_ambiguous_storage_label_stays_unknown():
    result = classify(product(source_categories=["냉장/냉동"], name_clean="???"), "onemart", RULES)
    assert result.storage == "unknown"
    assert result.storage_review_reason == "ambiguous_label"


def test_halal_unknown_without_store_evidence():
    result = classify(product(source_categories=["정육"], name_clean="한돈 삼겹살"), "dkj", RULES)
    assert result.halal_status == "unknown", "매장이 표시하지 않으면 판정하지 않는다"


def test_pork_in_name_does_not_touch_category_review():
    result = classify(product(source_categories=["정육"], name_clean="Pork Belly 삼겹살"), "dkj", RULES)
    assert result.primary_category == "meat"
    assert result.confidence == "high"
    assert result.category_review_reason is None
    assert result.halal_review_reason == "name_suggests_non_halal"


# --- 제외 신호 ------------------------------------------------------------

def test_excluded_labels_are_kept_as_flags():
    result = classify(
        product(source_categories=["면류", "New", "★특가★", "B2B & Wholesale", "Best Seller"]),
        "dkj", RULES,
    )
    assert result.primary_category == "noodles"
    assert set(result.marketing_flags) == {"new", "promotion", "merchandising"}
    assert result.channel_flags == ["sales_channel"]


def test_b2b_is_channel_not_promotion():
    entry = RULES.labels["B2B & Wholesale"]
    assert entry["flag"] == "sales_channel"
    assert RULES.flag_kind["sales_channel"] == "channel"
    assert RULES.flag_kind["promotion"] == "marketing"
    assert RULES.labels["Best Seller"]["flag"] == "merchandising"


def test_kpop_photocards_is_a_real_category_not_marketing():
    """'Photocards' 안의 'hot' 때문에 정규식이 잡던 오탐."""
    entry = RULES.labels["KPOP Photocards"]
    assert entry["c"] == ["lifestyle-stationery"]
    assert "flag" not in entry
    result = classify(product(source_collections=["KPOP Photocards"]), "asaks", RULES)
    assert result.primary_category == "lifestyle-stationery"
    assert result.marketing_flags == []


# --- 단일 문자 CJK 오탐 ---------------------------------------------------

def test_single_char_cjk_terms_are_dropped():
    """'김' 이 '김치'·'김밥' 에 붙는 것을 막는다."""
    assert "김" not in RULES.name_terms["seaweed"]
    assert "미역" in RULES.name_terms["seaweed"]


def test_multiple_name_matches_go_to_review_not_first_hit():
    """라벨 근거가 없고 상품명이 두 카테고리를 가리키면 하나를 고르지 않는다."""
    result = classify(product(name_clean="라면 만두 세트"), "dkj", RULES)
    assert result.confidence == "review"
    assert result.category_review_reason == "unresolved_name"
    assert result.primary_category is None
    assert set(result.candidates) >= {"noodles", "ready-meals"}
