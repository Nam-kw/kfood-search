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


def test_image_path_only_when_mirrored_file_exists(tmp_path) -> None:
    """미러링된 파일이 실제로 있을 때만 im 경로를 넣는다.

    파일이 없는데 경로를 내보내면 카드가 깨진 이미지를 요청한다.
    """
    images_root = tmp_path / "images"
    (images_root / "hmart").mkdir(parents=True)
    (images_root / "hmart" / "107.webp").write_bytes(b"webp")

    product = {
        "source_product_id": "107",
        "source_variant_id": None,
        "name_clean": "상품",
        "price": 10.0,
        "availability": "in_stock",
        "category_ids": ["other"],
        "url": "https://example.com/product/107",
    }
    mirrored = _compact_product("hmart", product, images_root)
    assert mirrored["im"] == "/images/hmart/107.webp"

    missing = _compact_product("hmart", {**product, "source_product_id": "999"}, images_root)
    assert "im" not in missing


def test_public_index_looks_for_images_next_to_data(tmp_path) -> None:
    """이미지는 public/images 에 있고 인덱스는 public/data 에 쓰인다.

    인덱서가 public/data/images 를 보면 사진을 하나도 찾지 못한다. 실제로 그렇게 만들었다가
    인덱스에 im 이 0개가 된 적이 있어 회귀 테스트로 남긴다.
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

    public_root = tmp_path / "public" / "data"
    public_root.mkdir(parents=True)
    images_dir = tmp_path / "public" / "images" / "hmart"
    images_dir.mkdir(parents=True)
    (images_dir / "107.webp").write_bytes(b"webp")

    build_public_indexes(data_root, public_root)

    index = json.loads((public_root / "search-index.json").read_text(encoding="utf-8"))
    assert index["items"][0]["im"] == "/images/hmart/107.webp"
