from scraper.normalize import (
    classify_categories,
    extract_metadata,
    is_valid_gtin,
    normalize_text,
    parse_price,
)


def test_punctuation_becomes_spaces() -> None:
    assert normalize_text("120g-5pack") == "120g 5pack"


def test_price_parses_aed_and_dhs() -> None:
    assert parse_price("AED 19.35") == 19.35
    assert parse_price("26.25 DHS") == 26.25
    assert parse_price("AED 0") is None


def test_gtin_checksum() -> None:
    assert is_valid_gtin("8801242651188")
    assert not is_valid_gtin("8801242651189")


def test_expiry_and_promotion_are_preserved_as_fields() -> None:
    raw = "Weekend Sale] 상품 450gm_유통기한 2027. 04. 14 [8809901605077]"
    clean, expiry, promotion, gtin = extract_metadata(raw)
    assert clean == "상품 450gm"
    assert expiry == "2027-04-14"
    assert promotion == "Weekend Sale"
    assert gtin == "8809901605077"


def test_short_korean_term_does_not_match_inside_word() -> None:
    definitions = [{"id": "seaweed", "terms": ["김"]}]
    assert classify_categories("김", [], definitions) == ["seaweed"]
    assert classify_categories("김치", [], definitions) == ["other"]
    assert classify_categories("김밥", [], definitions) == ["other"]


def test_household_source_category_overrides_food_word_in_name() -> None:
    definitions = [
        {"id": "household", "terms": ["생활용품"], "sources": {"dkj": ["생활용품"]}},
        {"id": "sauces", "terms": ["간장"]},
    ]
    assert classify_categories("간장 종지", ["생활용품"], definitions, shop="dkj") == ["household"]
