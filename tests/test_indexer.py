import json

from scraper.indexer import (
    _balanced_preview,
    _compact_product,
    _compact_shop_meta,
    build_public_indexes,
)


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
            "source_image_url": "https://images.example.com/product/1876.jpg",
        },
    )
    assert item["rid"] == "onemart:1876:_"
    assert item["p"] == 10.0
    assert item["ps"] == "valid"
    assert "source_image_url" not in item
    assert "im" not in item


def test_explicit_zero_promotion_keeps_null_price_and_status() -> None:
    item = _compact_product(
        "onemart",
        {
            "source_product_id": "1887",
            "source_variant_id": None,
            "name_clean": "매장 표기 AED 0 상품",
            "price": None,
            "price_status": "explicit_free_promotion",
            "promotion_label": "Free",
            "availability": "in_stock",
            "category_ids": ["noodles"],
            "url": "https://example.com/product/1887",
        },
    )

    assert "p" in item
    assert item["p"] is None
    assert item["ps"] == "explicit_free_promotion"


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


def test_image_url_only_for_active_manifest_entries() -> None:
    """`im` 은 파일 존재가 아니라 image-manifest 가 정한다.

    R2 에 올라가 확인된 것(`active`)만 나간다. `pending` 을 내보내면 아직 없는
    주소를 카드가 요청해 404 가 된다.
    """
    product = {
        "source_product_id": "107",
        "source_variant_id": None,
        "name_clean": "상품",
        "price": 10.0,
        "availability": "in_stock",
        "category_ids": ["other"],
        "url": "https://example.com/product/107",
    }
    entries = {
        "hmart:107:_": {
            "publication_status": "active",
            "object_key": "images/hmart/abc.webp",
        },
        "hmart:108:_": {
            "publication_status": "pending",
            "object_key": "images/hmart/def.webp",
        },
    }

    live = _compact_product("hmart", product, entries)
    assert live["im"] == "https://images.korea-in-uae.com/images/hmart/abc.webp"

    not_yet = _compact_product("hmart", {**product, "source_product_id": "108"}, entries)
    assert "im" not in not_yet

    unknown = _compact_product("hmart", {**product, "source_product_id": "999"}, entries)
    assert "im" not in unknown


def test_no_image_url_for_stale_or_disabled_entries() -> None:
    """상품이 사라졌거나 사람이 내린 사진은 화면에 나가지 않는다."""
    product = {
        "source_product_id": "107",
        "source_variant_id": None,
        "name_clean": "상품",
        "price": 10.0,
        "availability": "in_stock",
        "category_ids": ["other"],
        "url": "https://example.com/product/107",
    }
    for status in ("stale", "disabled"):
        entries = {
            "hmart:107:_": {
                "publication_status": status,
                "object_key": "images/hmart/abc.webp",
            }
        }
        assert "im" not in _compact_product("hmart", product, entries)


def test_public_index_reads_the_image_manifest(tmp_path) -> None:
    """인덱서가 data/image-manifest.json 을 읽어 `im` 을 만든다.

    이전에는 public/images 의 파일 존재를 봤다. 그때 인덱서가 엉뚱한 디렉터리를
    보는 바람에 im 이 0개가 된 적이 있어, 경로가 아니라 manifest 를 보도록 바꿨다.
    """
    data_root = tmp_path / "data"
    (data_root / "shops").mkdir(parents=True)
    (data_root / "manifest.json").write_text(
        json.dumps({"shops": {"hmart": {"name": "Hanarum Mart", "status": "fresh"}}}),
        encoding="utf-8",
    )
    (data_root / "shops" / "hmart.json").write_text(
        json.dumps(
            {
                "meta": {"shop": "hmart"},
                "products": [
                    {
                        "source_product_id": "107",
                        "source_variant_id": None,
                        "name_clean": "상품",
                        "price": 10.0,
                        "price_status": "valid",
                        "availability": "in_stock",
                        "category_ids": ["other"],
                        "url": "https://example.com/product/107",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    (data_root / "image-manifest.json").write_text(
        json.dumps(
            {
                "items": {
                    "hmart:107:_": {
                        "publication_status": "active",
                        "object_key": "images/hmart/abc.webp",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    public_root = tmp_path / "public" / "data"
    public_root.mkdir(parents=True)

    build_public_indexes(data_root, public_root)

    index = json.loads((public_root / "search-index.json").read_text(encoding="utf-8"))
    assert index["items"][0]["im"] == "https://images.korea-in-uae.com/images/hmart/abc.webp"
