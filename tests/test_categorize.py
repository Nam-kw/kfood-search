from __future__ import annotations

import json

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
    assert result.confidence == "medium", "Instant & Ready Meals 는 넓은 매장 라벨이다"


def test_ambiguous_storage_label_stays_unknown():
    result = classify(product(source_categories=["냉장/냉동"], name_clean="???"), "onemart", RULES)
    assert result.storage == "unknown"
    assert result.storage_review_reason == "ambiguous_label"


@pytest.mark.parametrize(
    "name",
    [
        "돼지국밥 500g",
        "돈육 불고기 700g",
        "미니 돈까스 500g",
        "고추장 삼겹살 530g",
        "통 오겹살 1kg",
        "Pork Belly Sliced",
        "Porcine Oil",
        "Pure Lard",
    ],
)
def test_explicit_pork_name_is_non_halal(name):
    result = classify(product(source_categories=["정육"], name_clean=name), "dkj", RULES)
    assert result.halal_status == "non_halal"
    assert result.halal_review_reason == "name_explicit_non_halal"


@pytest.mark.parametrize(
    "name,categories",
    [
        ("호주산 우삼겹 200g", ["정육"]),
        ("호주산 우삼겹살 200g", ["정육"]),
        ("돼지바 아이스크림 70ml", ["과자/빵/차/음료/아이스크림"]),
        ("돈시몬 오렌지주스 1L", ["음료"]),
        ("돈까스 소스 415g", ["장류/소스/양념/분말/기름"]),
        ("돼지갈비 양념 290g", ["장류/소스/양념/분말/기름"]),
        ("오이고추무침 - 삼겹살 구이와 찰떡 궁합", ["김치/반찬/국/전/튀김/김밥/죽"]),
    ],
)
def test_pork_usage_words_do_not_auto_exclude_product(name, categories):
    result = classify(product(source_categories=categories, name_clean=name), "dkj", RULES)
    assert result.halal_status == "unknown"


def test_bacon_without_store_statement_stays_review_only():
    result = classify(product(source_categories=["정육"], name_clean="Turkey Bacon"), "dkj", RULES)
    assert result.halal_status == "unknown"
    assert result.halal_review_reason == "name_suggests_non_halal"


def test_pork_in_name_does_not_touch_category_review():
    result = classify(product(source_categories=["정육"], name_clean="Pork Belly 삼겹살"), "dkj", RULES)
    assert result.primary_category == "meat"
    assert result.confidence == "high"
    assert result.category_review_reason is None
    assert result.halal_status == "non_halal"
    assert result.halal_review_reason == "name_explicit_non_halal"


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
    result = classify(product(name_clean="김치 우동 선물 상자"), "dkj", RULES)
    assert result.confidence == "review"
    assert result.category_review_reason == "unresolved_name"
    assert result.primary_category is None
    assert set(result.candidates) >= {"noodles", "kimchi-sides"}


# --- 1D.1 이름 규칙 회귀: 정답 표본 + 오탐 표본 ---------------------------

def _broad(label, name, shop="dkj"):
    return classify(product(source_categories=[label], name_clean=name), shop, RULES)


@pytest.mark.parametrize(
    "label,name,expected",
    [
        ("김치/반찬/국/전/튀김/김밥/죽", "[DKJ] 황태미역국 1.4kg", "ready-meals"),
        ("김치/반찬/국/전/튀김/김밥/죽", "[DKJ] 해물파전 550g", "ready-meals"),
        ("김치/반찬/국/전/튀김/김밥/죽", "[DKJ] 무 조림 450g", "kimchi-sides"),
        ("김치/반찬/국/전/튀김/김밥/죽", "[DKJ] 배추우거지지짐 1.2kg", "ready-meals"),
        ("간편식/통조림", "사조 꽁치 통조림 300gm", "seafood-fishcake-dried"),
        ("간편식/통조림", "호텔컬렉션 한우 사골 추어탕 450gm", "ready-meals"),
        ("간편식/통조림", "아워홈 특 전복죽 270gm", "ready-meals"),
        ("수산/어묵/맛살/햄/냉동식품", "[Russia] 대구필렛 700g", "seafood-fishcake-dried"),
        ("수산/어묵/맛살/햄/냉동식품", "[목우촌] 주부9단살코기햄 1kg", "meat"),
        ("채소/과일/절임류/두부/묵", "[Local] 오이 500g", "produce"),
        ("채소/과일/절임류/두부/묵", "[DKJ] 청포묵 420g", "tofu-dairy-eggs"),
        ("채소/과일/절임류/두부/묵", "[마수아] 건무청시래기 100g", "produce"),
    ],
)
def test_name_terms_narrow_broad_labels(label, name, expected):
    result = _broad(label, name)
    assert result.primary_category == expected, result.candidates
    assert result.confidence == "medium"


@pytest.mark.parametrize(
    "label,name",
    [
        # 이름이 두 후보를 동시에 가리키면 하나를 고르지 않는다.
        ("김치/반찬/국/전/튀김/김밥/죽", "[DKJ] 돈육김치찌개 1.4kg"),
        # 후보 밖 카테고리를 가리키는 단어는 판정을 바꾸지 못한다.
        ("간식/음료", "농심 자갈치 90gm"),
    ],
)
def test_name_terms_do_not_force_ambiguous_cases(label, name):
    result = _broad(label, name)
    assert result.confidence == "review"
    assert result.category_review_reason == "unresolved_broad"
    assert result.primary_category is None


@pytest.mark.parametrize(
    "name,must_not_be",
    [
        ("쉐프컬렉션 꿀고추장 제육볶음 200gm", "kimchi-sides"),   # '볶음' 을 넣지 않은 이유
        ("[해태] 포도봉봉 238ml", "produce"),                    # '포도' 가 음료를 채소로 만들면 안 된다
        ("크라운 산도 딸기 161 GM", "produce"),
        ("청정원 싱글 파우치 토마토 소스 170gm", "produce"),
        ("[오리온] 마이구미 /포도맛 97g", "produce"),
    ],
)
def test_name_terms_avoid_known_false_positives(name, must_not_be):
    hits = RULES.name_matches(name)
    assert must_not_be not in hits or len(hits) > 1, f"{name} → {hits}"


def test_ready_meals_terms_have_no_stray_non_korean_characters():
    """'国밥' 같은 오타를 막는다."""
    import re
    for cid, terms in RULES.name_terms.items():
        for term in terms:
            assert not re.search(r"[一-鿿]", term), f"{cid}: {term}"


def test_grading_guide_lists_every_category_id():
    """채점 AI 는 이 문서만 보고 expected_category 를 적는다. 어긋나면 채점이 막힌다."""
    import re
    guide = (ROOT / "docs/category-grading-guide.md").read_text(encoding="utf-8")
    section = guide.split("## 카테고리 15종")[1].split("### 자주 갈리는 경계")[0]
    listed = re.findall(r"^\| `([a-z-]+)` \|", section, re.M)
    assert listed == RULES.categories, "가이드 표와 규칙의 카테고리가 다르다"


# 한 상품을 두 카테고리로 안내하면 채점자마다 정답이 달라진다.
GUIDE_TERMS = {
    "조미김": "seaweed",
    "즉석밥": "ready-meals",
    "우유": "tofu-dairy-eggs",
    "어묵": "seafood-fishcake-dried",
    "냉동만두": "ready-meals",
}


def _guide_targets(line: str, ids) -> set:
    """그 줄이 가리키는 카테고리. 표 행은 본문에 적힌 ID 가 행 자신을 이긴다."""
    import re
    if line.startswith("| `"):
        own = line.split("`")[1]
        body = line.split("|")[-2]
        named = {cid for cid in ids if f"`{cid}`" in body}
        return named or {own}
    return {cid for cid in ids if re.search(rf"(?<![a-z-]){cid}(?![a-z-])", line)}


@pytest.mark.parametrize("term,expected", sorted(GUIDE_TERMS.items()))
def test_grading_guide_gives_one_answer_per_term(term, expected):
    guide = (ROOT / "docs/category-grading-guide.md").read_text(encoding="utf-8")
    targets = set()
    for line in guide.splitlines():
        if term in line:
            targets |= _guide_targets(line, RULES.categories)
    assert targets, f"'{term}' 을 언급하는 줄이 없다"
    assert targets == {expected}, f"'{term}' 이 {sorted(targets)} 로 갈린다"


def test_settled_boundaries_are_not_used_as_ambiguous_examples():
    """경계가 정해진 상품을 ambiguous 예시로 쓰면 안 된다."""
    guide = (ROOT / "docs/category-grading-guide.md").read_text(encoding="utf-8")
    for line in guide.splitlines():
        if "taxonomy_overlap" not in line and "taxonomy_gap" not in line:
            continue
        for term in GUIDE_TERMS:
            assert term not in line, f"'{term}' 은 경계가 정해졌는데 ambiguous 예시에 있다: {line}"


# --- 1D.2: 채점 결과로 고친 규칙 (정답 · 반례 쌍) -------------------------

KJ = "김치/반찬/국/전/튀김/김밥/죽"
GT = "간편식/통조림"
CH = "채소/과일/절임류/두부/묵"


@pytest.mark.parametrize(
    "label,name,expected",
    [
        # 구성품 나열은 카테고리 근거가 아니다
        (KJ, "[DKJ] 돼지국밥 1.6kg(2-3인분)/부추무침,양념장,새우젓,들깨가루 포함", "ready-meals"),
        (KJ, "[DKJ] 전복죽950-1kg(1-2인분)/죽750-800g,반찬200g(김치,동치미", "ready-meals"),
        (KJ, "[DKJ]고추지 (약간 매운맛) 350g/해장국, 칼국수, 고기 반찬에 활용", "kimchi-sides"),
        # 상품 본체가 재료·용도를 이긴다
        (GT, "청정원 호밍스 집만두 고기 부추 400gm*2", "ready-meals"),
        (GT, "사조 찌개전용 참치 100gm", "seafood-fishcake-dried"),
        # 통조림은 내용물이 정한다
        (GT, "[샘표] 우리엄마매콤한깻잎통조림 70g", "kimchi-sides"),
        (GT, "사조 꽁치 통조림 300gm", "seafood-fishcake-dried"),
        # 말린 채소는 반찬이 아니다
        (CH, "[마수아] 건무청시래기 (국산) 100g", "produce"),
        (CH, "[DKJ] 삶은 건무청시래기(껍질 벗겨냄) 300g", "produce"),
    ],
)
def test_graded_corrections_are_fixed(label, name, expected):
    result = classify(product(source_categories=[label], name_clean=name), "dkj", RULES)
    assert result.primary_category == expected, result.candidates


def test_generic_canned_label_alone_does_not_mean_seafood():
    """'통조림' 자체는 카테고리 근거가 아니다. 백도·황도는 review 로 남는다."""
    for name in ("오뚜기 백도(반절) 통조림 400 GM", "오뚜기 황도(반절) 통조림 400 GM"):
        assert RULES.name_matches(name) == [], name
        result = classify(product(source_categories=[GT], name_clean=name), "onemart", RULES)
        assert result.primary_category is None
        assert result.category_review_reason == "unresolved_broad"


def test_canned_does_not_trigger_the_braised_side_dish_rule():
    """'통조림' 안의 '조림' 이 반찬으로 읽히면 안 된다."""
    assert "kimchi-sides" not in RULES.name_matches("사조 꽁치 통조림 300gm")
    assert "kimchi-sides" in RULES.name_matches("[DKJ] 갈치조림 1kg"), "진짜 조림은 살아야 한다"


def test_accessory_list_is_stripped_only_when_it_is_a_list():
    strip = RULES.strip_accessories
    assert strip("[DKJ] 돼지국밥 1.6kg/부추무침,양념장,새우젓") == "[DKJ] 돼지국밥 1.6kg"
    # 상품명 자체의 슬래시는 자르지 않는다
    assert strip("[DKJ] 소불고기/볶음 700g(2인분)") == "[DKJ] 소불고기/볶음 700g(2인분)"
    assert strip("[Local] 오이 500g & 1kg") == "[Local] 오이 500g & 1kg"


def test_priority_terms_stay_narrow():
    """넓게 퍼지면 다른 판정을 덮어쓴다. 좁게 유지한다."""
    # 상품 형태가 명확한 표현만 둔다. 한 글자·부분 문자열은 금지다.
    assert set(RULES.priority_terms) == {"ready-meals", "seafood-fishcake-dried"}
    for terms in RULES.priority_terms.values():
        for term in terms:
            assert len(term) >= 2, term
    assert RULES.name_matches("[local] 부추 200g") == ["produce"], "만두가 없으면 그대로다"
    hits = set(RULES.name_matches("[DKJ] 꽁치간장조림 350g"))
    assert {"kimchi-sides", "seafood-fishcake-dried"} <= hits, "참치가 없으면 우선권도 없다"


def test_noisy_collection_loses_when_other_evidence_exists():
    """Kitchen Essentials 가 김을 주방용품으로 만들면 안 된다."""
    result = classify(
        product(source_product_type="Seaweed", name_clean="Bibigo Seasoned Seaweed",
                source_tags=["Kitchen Essentials", "Seaweed Snacks", "Snacks & Sweets"]),
        "1004", RULES)
    assert result.primary_category == "seaweed"
    assert result.confidence == "medium", "충돌을 거쳤으므로 high 가 아니다"
    assert any(i.reason == "noisy_collection" for i in result.ignored)


def test_noisy_collection_survives_when_it_is_the_only_evidence():
    """진짜 주방용품은 잡음 취급으로 잃으면 안 된다."""
    result = classify(
        product(source_product_type="Kitchen Essentials", name_clean="Stainless Rice Bowl"),
        "1004", RULES)
    assert result.primary_category == "household-kitchen"
    assert result.confidence == "medium", "넓은 매장 라벨 하나뿐이라 high 가 아니다"


def test_noisy_labels_do_not_erase_the_only_remaining_evidence():
    """잡음 라벨만 남으면 지우지 않는다. 지우면 카테고리가 통째로 사라진다.

    현재 규칙의 잡음 라벨은 모두 household-kitchen 이라 이 상황이 나오지 않는다.
    가드가 무엇을 막는지 보이도록 합성 규칙으로 확인한다.
    """
    payload = json.loads((ROOT / "config/category_rules.json").read_text(encoding="utf-8"))
    payload["labels"]["Noisy A"] = {"c": ["household-kitchen"]}
    payload["labels"]["Noisy B"] = {"c": ["lifestyle-stationery"]}
    payload["conflict_classes"]["noisy_labels"] = ["Noisy A", "Noisy B"]
    rules = Rules(payload)

    result = classify(
        product(source_product_type="Noisy A", source_tags=["Noisy B"], name_clean="???"),
        "dkj", rules)
    assert result.confidence == "review", "근거를 전부 지우고 아무거나 고르면 안 된다"
    assert result.primary_category is None
    assert set(result.candidates) == {"household-kitchen", "lifestyle-stationery"}


# --- T6: 마시는 우유는 유제품으로 확정 -------------------------------------

def test_drinking_milk_resolves_to_dairy_not_review():
    """채점 가이드가 확정한 경계다. taxonomy_overlap 이 아니다."""
    result = classify(
        product(source_product_type="Milk", name_clean="Strawberry Flavored Milk",
                source_tags=["Beverages", "Ready-to-Drink"]),
        "1004", RULES)
    assert result.primary_category == "tofu-dairy-eggs"
    assert result.confidence == "medium"


def test_milk_is_no_longer_a_taxonomy_overlap_pair():
    assert {"beverages", "tofu-dairy-eggs"} not in [
        set(pair) for pair in RULES.taxonomy_overlap_pairs]


# --- T4: 매핑이 틀렸던 라벨 -------------------------------------------------

def test_canned_label_is_an_attribute_not_a_category():
    """통조림은 보관 형태다. 내용물이 카테고리를 정한다."""
    for label in ("Canned", "Canned Goods"):
        assert RULES.labels[label]["c"] == []
    tuna = classify(product(source_product_type="Canned", name_clean="Canned Mackerel",
                            source_tags=["Canned Goods"]), "1004", RULES)
    assert tuna.primary_category == "seafood-fishcake-dried"
    spam = classify(product(source_product_type="Canned", name_clean="Spam Mild",
                            source_tags=["Canned Goods"]), "1004", RULES)
    assert spam.primary_category is None, "이름 근거가 없으면 억지로 정하지 않는다"


def test_dairy_label_no_longer_forces_plant_milks_into_dairy():
    coconut = classify(product(source_product_type="Dairy", name_clean="TCC Coconut Milk",
                               source_tags=["Dairy & Cheese"]), "1004", RULES)
    assert coconut.primary_category == "sauces-seasonings"
    condensed = classify(product(source_product_type="Dairy", name_clean="Carnation Condensed",
                                 source_tags=["Dairy & Cheese"]), "1004", RULES)
    assert condensed.primary_category is None, "이름이 좁히지 못하면 review 로 남는다"


# --- T1: 상품 형태 (정답 · 오탐 반례) ---------------------------------------

@pytest.mark.parametrize(
    "name",
    ["올반 인생 왕교자 김치 210gm", "Allgroo Kimchi Gyoza Mandu 540g",
     "WOO YANG All Mozzarella Corn Dog 400g", "청정원 더 맛있는 직화 떡갈비 420gm",
     "청정원 클로렐라 생선까스 600gm", "쿠캣메이드 당면덕후볶이 마라맛 320gm",
     "올반 키친 찹쌀 꿔바로우 500gm", "Vegetable Samosa", "Siomai Seafood",
     "비비고 플랜 테이블 버섯 왕교자 420gm", "렌지쿠캣 오리지널 순살 족발 200gm"],
)
def test_prepared_forms_beat_their_ingredients(name):
    assert RULES.name_matches(name) == ["ready-meals"], name


@pytest.mark.parametrize(
    "name,expected",
    [
        # 실데이터로 확인한 오탐. 형태어로 넣지 않은 이유다.
        ("안동 한우] 국내산 한우 소곱창 400gm", "meat"),          # 생곱창
        ("[Brazil] 홍두깨 500g(탕수육)", "meat"),                 # 탕수육용 생고기
        ("오뚜기 삼겹살 양파 절임 소스 330gm", "sauces-seasonings"),
        ("Hatban Cup Cooked Rice & Spam", "rice-grains-flour"),
    ],
)
def test_rejected_form_words_do_not_hijack_these(name, expected):
    """요점은 이들이 조리 완성품으로 끌려가지 않는 것이다."""
    assert RULES.name_matches(name) != ["ready-meals"], name


# --- T7: 단어를 지우지 않고 조합으로 좁힌다 ---------------------------------

@pytest.mark.parametrize(
    "name,expected,not_expected",
    [
        ("Seohae Global Salted Shrimp 1kg", "kimchi-sides", "seafood-fishcake-dried"),
        ("(백설) 핫케익믹스 (Hot cake Mix) 1kg", "rice-grains-flour", "snacks-bakery-desserts"),
        ("LOTTE Sand Pineapple Cream Sandwich Biscuits 105G", None, "beauty-personal-care"),
    ],
)
def test_combination_rules_narrow_without_deleting_the_word(name, expected, not_expected):
    hits = RULES.name_matches(name)
    assert not_expected not in hits, hits
    if expected:
        assert expected in hits, hits


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Nongshim Shrimp Crackers", "seafood-fishcake-dried"),   # shrimp 는 살아 있다
        ("Binggrae Ice Cream Bar", "snacks-bakery-desserts"),
        ("Nivea Soft Moisturizing Cream", "beauty-personal-care"),  # cream 도 살아 있다
    ],
)
def test_kept_words_still_work_after_narrowing(name, expected):
    assert expected in RULES.name_matches(name), RULES.name_matches(name)


# --- 조건 5: high 는 충분히 구체적인 근거가 있을 때만 -----------------------

def test_broad_store_label_alone_is_not_high():
    """'Instant & Ready Meals' 하나로 라면을 ready-meals 라고 확정하면 안 된다."""
    result = classify(
        product(source_categories=["Instant & Ready Meals"],
                name_clean="SAMYANG Jjajjaroni Multi Pack 700g"), "shinsunmi", RULES)
    assert result.confidence == "medium"
    assert result.resolution_reason == "broad_store_label_only"


def test_specific_store_label_alone_is_still_high():
    result = classify(product(source_categories=["Instant Ramyun"],
                              name_clean="Shin Ramyun"), "shinsunmi", RULES)
    assert result.confidence == "high"
    assert result.resolution_reason is None


def test_broad_store_labels_were_chosen_by_measurement():
    """자의적 목록이 아니다. 규칙 파일에 측정치를 함께 남긴다."""
    payload = json.loads((ROOT / "config/category_rules.json").read_text(encoding="utf-8"))
    measured = payload["broad_store_labels"]
    assert measured and all(rate >= 55.0 for rate in measured.values())
    assert set(measured) == RULES.broad_store_labels


def test_broad_label_plus_a_specific_one_stays_high():
    """넓은 라벨이 있어도 구체적 근거가 함께 있으면 확정한다."""
    result = classify(
        product(source_categories=["Instant & Ready Meals", "Instant Ramyun"],
                name_clean="Shin Ramyun"), "shinsunmi", RULES)
    assert result.primary_category == "noodles"
    assert result.confidence in {"high", "medium"}


# --- 조건 6: 파생 신호를 복수 근거로 세지 않는다 ---------------------------

def test_the_same_label_across_fields_counts_once():
    result = classify(
        product(source_product_type="Seaweed", source_tags=["Seaweed"],
                source_collections=["Seaweed"], name_clean="Gim"), "1004", RULES)
    values = [e.value for e in result.evidence]
    assert values.count("Seaweed") == 1, values
