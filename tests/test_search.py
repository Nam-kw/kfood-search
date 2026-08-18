from scraper.search import expand_query, search_items


ALIASES = [
    {"syn": ["고추장", "gochujang", "red pepper paste"]},
    {"syn": ["라면", "ramyun", "ramen"], "weak": ["noodle"]},
    {"syn": ["컵라면", "cup ramyun", "cup ramen", "cup noodle", "사발면", "큰사발"]},
    {"syn": ["김", "gim", "seaweed"]},
    {"syn": ["한국", "korean"]},
    {"syn": ["과자", "snack", "snacks"], "categories": ["snacks"]},
]


def test_alias_expansion_is_bidirectional() -> None:
    assert ("고추장", 0.8) in expand_query("gochujang", ALIASES)
    assert ("gochujang", 0.8) in expand_query("고추장", ALIASES)


def test_weak_alias_has_lower_weight() -> None:
    assert ("noodle", 0.3) in expand_query("라면", ALIASES)


def test_cup_ramyun_alias_finds_existing_product_terms() -> None:
    items = [
        {"rid": "a:1:_", "n": "육개장 사발면", "s": "a", "a": "in_stock", "p": 5},
        {"rid": "b:1:_", "n": "Spicy Cup Noodle", "s": "b", "a": "in_stock", "p": 7},
    ]

    results = search_items("컵라면", items, ALIASES)

    assert {item["rid"] for item in results} == {"a:1:_", "b:1:_"}


def test_short_korean_query_does_not_match_kimchi_or_gimbap() -> None:
    items = [
        {"rid": "a:1:_", "n": "김", "s": "a", "a": "in_stock", "p": 5},
        {"rid": "a:2:_", "n": "김치", "s": "a", "a": "in_stock", "p": 6},
        {"rid": "a:3:_", "n": "김밥", "s": "a", "a": "in_stock", "p": 7},
    ]
    results = search_items("김", items, ALIASES)
    assert [item["rid"] for item in results] == ["a:1:_"]


def test_out_of_stock_is_ranked_last() -> None:
    items = [
        {"rid": "a:1:_", "n": "ramyun", "s": "a", "a": "out_of_stock", "p": 3},
        {"rid": "b:1:_", "n": "ramyun", "s": "b", "a": "in_stock", "p": 5},
    ]
    results = search_items("ramyun", items, ALIASES)
    assert [item["s"] for item in results] == ["b", "a"]


def test_korean_context_token_does_not_block_snack_discovery() -> None:
    items = [
        {"rid": "a:1:_", "n": "Korean Corn Snack", "s": "a", "a": "in_stock", "p": 5},
        {"rid": "a:2:_", "n": "Japanese Corn Snack", "s": "a", "a": "in_stock", "p": 6},
    ]
    results = search_items("한국 과자", items, ALIASES)
    assert [item["rid"] for item in results] == ["a:1:_", "a:2:_"]


def test_category_boosts_actual_food_above_related_utensil() -> None:
    aliases = [{"syn": ["간장", "soy sauce"], "categories": ["sauces"]}]
    items = [
        {"rid": "a:1:_", "n": "간장 종지", "s": "a", "a": "in_stock", "p": 2, "c": ["household"]},
        {"rid": "a:2:_", "n": "진간장 500ml", "s": "a", "a": "in_stock", "p": 8, "c": ["sauces"]},
    ]
    results = search_items("간장", items, aliases)
    assert [item["rid"] for item in results] == ["a:2:_", "a:1:_"]


def test_equal_search_results_use_rid_as_stable_tiebreaker() -> None:
    items = [
        {"rid": "b:2:_", "n": "ramyun", "s": "b", "a": "in_stock", "p": 5},
        {"rid": "a:1:_", "n": "ramyun", "s": "a", "a": "in_stock", "p": 5},
    ]

    results = search_items("ramyun", items, ALIASES)

    assert [item["rid"] for item in results] == ["a:1:_", "b:2:_"]
