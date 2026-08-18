from scraper.indexer import _balanced_preview, _compact_product, _compact_shop_meta


def test_public_shop_meta_includes_display_name() -> None:
    meta = _compact_shop_meta(
        "hmart",
        {
            "name": "Hanarum Mart",
            "last_success_at": "2026-08-17T14:11:28Z",
            "status": "fresh",
            "product_count": 218,
        },
    )

    assert meta["name"] == "Hanarum Mart"


def test_record_id_has_variant_sentinel() -> None:
    item = _compact_product(
        "onemart",
        {
            "source_product_id": "1876",
            "source_variant_id": None,
            "name_clean": "상품",
            "price": 10.0,
            "availability": "in_stock",
            "category_ids": ["other"],
            "url": "https://example.com/product/1876",
        },
    )
    assert item["rid"] == "onemart:1876:_"


def test_home_preview_rotates_shops() -> None:
    items = [
        {"rid": "a:1:_", "s": "a", "a": "in_stock"},
        {"rid": "a:2:_", "s": "a", "a": "in_stock"},
        {"rid": "b:1:_", "s": "b", "a": "in_stock"},
    ]
    preview = _balanced_preview(items, 3)
    assert [item["s"] for item in preview] == ["a", "b", "a"]


def test_home_preview_is_independent_of_input_order() -> None:
    items = [
        {"rid": "b:2:_", "s": "b", "a": "in_stock"},
        {"rid": "a:2:_", "s": "a", "a": "in_stock"},
        {"rid": "a:1:_", "s": "a", "a": "in_stock"},
        {"rid": "b:1:_", "s": "b", "a": "in_stock"},
    ]

    first = _balanced_preview(items, 4)
    second = _balanced_preview(reversed(items), 4)

    assert [item["rid"] for item in first] == ["a:1:_", "b:1:_", "a:2:_", "b:2:_"]
    assert first == second
