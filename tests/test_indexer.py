import json
from pathlib import Path

import pytest

from scraper.indexer import (
    _compact_product,
    _compact_shop_meta,
    _has_promotion_badge,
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


def test_public_product_exposes_only_classifier_approved_non_halal() -> None:
    product = {
        "source_product_id": "1888",
        "source_variant_id": None,
        "name_clean": "논할랄 표시 상품",
        "price": 10.0,
        "price_status": "valid",
        "availability": "in_stock",
        "category_ids": ["other"],
        "url": "https://example.com/product/1888",
    }
    marked = {"results": {"onemart": {"1888": {
        "c": "meat", "cf": "high", "h": "non_halal",
    }}}}
    unmarked = {"results": {"onemart": {"1888": {
        "c": "meat", "cf": "high",
    }}}}

    assert _compact_product("onemart", product, None, marked)["h"] == "non_halal"
    assert "h" not in _compact_product("onemart", product, None, unmarked)
    assert "h" not in _compact_product("onemart", product, None, None)


@pytest.mark.parametrize(
    "item",
    [
        {"promo": "SALE"},
        {"cp": 12.0},
        {"ps": "explicit_free_promotion"},
    ],
)
def test_every_visible_promotion_badge_enters_the_promotion_index(item) -> None:
    assert _has_promotion_badge(item)


def test_plain_product_does_not_enter_the_promotion_index() -> None:
    assert not _has_promotion_badge({"ps": "valid"})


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


def test_home_has_no_category_previews(tmp_path) -> None:
    """home.json 에 카테고리 미리보기를 넣지 않는다.

    38 KB 중 32.3 KB 가 이 필드였는데 화면에서 쓰는 곳이 없었다. home.json 은
    홈·카테고리·구매목록 세 경로가 서버 번들에 정적 import 하는 유일한 데이터라,
    여기 붙는 무게는 요청마다 CPU 로 돌아온다. 실제로 카탈로그를 번들에 넣었다가
    사이트 전체가 exceededCpu 로 503 이 난 적이 있다(2026-08-21).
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
                        "source_product_id": str(index),
                        "source_variant_id": None,
                        "name_clean": f"상품 {index}",
                        "price": 10.0 + index,
                        "price_status": "valid",
                        "availability": "in_stock",
                        "category_ids": ["noodles"],
                        "url": f"https://example.com/product/{index}",
                    }
                    for index in range(12)
                ],
            }
        ),
        encoding="utf-8",
    )

    public_root = tmp_path / "public" / "data"
    public_root.mkdir(parents=True)
    build_public_indexes(data_root, public_root)

    home = json.loads((public_root / "home.json").read_text(encoding="utf-8"))
    assert "categories" not in home, "홈이 쓰지 않는 미리보기를 내보내면 안 된다"
    assert set(home) == {"shops", "category_definitions"}
    assert "promotions" not in home, "상품을 홈 서버 번들에 다시 넣으면 안 된다"

    # 상품은 카테고리 파일에 그대로 있어야 한다. 미리보기를 없앤 것이지
    # 카테고리 데이터를 없앤 것이 아니다.
    noodles = json.loads((public_root / "categories" / "noodles.json").read_text(encoding="utf-8"))
    assert len(noodles["items"]) == 12


def test_promotion_index_contains_all_badged_products_without_a_preview_cap(tmp_path) -> None:
    """딱지가 붙은 상품은 품절 여부와 무관하게 전부 별도 파일에 들어간다."""
    data_root = tmp_path / "data"
    (data_root / "shops").mkdir(parents=True)
    (data_root / "manifest.json").write_text(
        json.dumps({"shops": {"hmart": {"name": "Hanarum Mart", "status": "fresh"}}}),
        encoding="utf-8",
    )
    products = [
        {
            "source_product_id": str(index),
            "source_variant_id": None,
            "name_clean": f"할인 상품 {index}",
            "price": 10.0,
            "price_status": "valid",
            "promotion_label": "SALE",
            "availability": "out_of_stock" if index == 0 else "in_stock",
            "category_ids": ["noodles"],
            "url": f"https://example.com/product/{index}",
        }
        for index in range(15)
    ]
    products.extend(
        [
            {
                "source_product_id": "compare",
                "name_clean": "정가 비교 상품",
                "price": 8.0,
                "price_status": "valid",
                "compare_at_price": 12.0,
                "availability": "in_stock",
                "category_ids": ["noodles"],
                "url": "https://example.com/product/compare",
            },
            {
                "source_product_id": "free",
                "name_clean": "조건부 특가 상품",
                "price": None,
                "price_status": "explicit_free_promotion",
                "availability": "in_stock",
                "category_ids": ["noodles"],
                "url": "https://example.com/product/free",
            },
            {
                "source_product_id": "plain",
                "name_clean": "일반 상품",
                "price": 9.0,
                "price_status": "valid",
                "availability": "in_stock",
                "category_ids": ["noodles"],
                "url": "https://example.com/product/plain",
            },
        ]
    )
    (data_root / "shops" / "hmart.json").write_text(
        json.dumps({"meta": {"shop": "hmart"}, "products": products}),
        encoding="utf-8",
    )

    public_root = tmp_path / "public" / "data"
    build_public_indexes(data_root, public_root)

    promotion_items = json.loads(
        (public_root / "promotions.json").read_text(encoding="utf-8")
    )["items"]
    ids = {item["rid"].split(":", 2)[1] for item in promotion_items}
    assert len(promotion_items) == 17, "12개 미리보기로 다시 잘리면 안 된다"
    assert {"0", "compare", "free"} <= ids
    assert "plain" not in ids


def test_home_uses_a_light_promotion_link_and_inline_category_expansion() -> None:
    page = (Path(__file__).resolve().parents[1] / "app/page.tsx").read_text(encoding="utf-8")
    categories = (Path(__file__).resolve().parents[1] / "app/components/home-categories.tsx").read_text(encoding="utf-8")
    assert 'href="/category?promo=1"' in page
    assert "ProductCard" not in page, "홈이 할인 상품 카드와 이미지를 다시 렌더하면 안 된다"
    assert "<HomeCategories" in page
    assert "<details" not in categories, "Safari에서 summary 순서가 달라지므로 쓰지 않는다"
    assert 'className={`category-more-toggle' in categories
    assert "더 많은 카테고리 보기" in categories
    assert categories.index('className="additional-categories"') < categories.index("category-more-toggle")


def test_no_source_file_reads_home_categories() -> None:
    """`home.categories` 소비자가 저장소에 없다는 것을 고정한다.

    없어진 필드를 나중에 누가 다시 참조하면 조용히 undefined 가 된다.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    offenders = []
    for path in list((root / "app").rglob("*.ts")) + list((root / "app").rglob("*.tsx")):
        text = path.read_text(encoding="utf-8")
        for marker in ("home.categories", "homeData.categories", "homeJson.categories"):
            if marker in text:
                offenders.append(f"{path.relative_to(root)}: {marker}")
    assert offenders == [], f"home.categories 를 다시 읽는 곳이 생겼다: {offenders}"
