from types import SimpleNamespace

from scraper.adapters.shopify import collect
from scraper.shops import SHOPS
from scraper.validation import ValidationError, validate_result


class FakeClient:
    def __init__(self, source_product):
        self.source_product = source_product

    def get(self, url: str):
        products = [] if "page=2" in url else [self.source_product]
        return SimpleNamespace(json=lambda: {"products": products})


def test_shopify_prefers_variant_image_then_product_lead_image() -> None:
    source = {
        "id": 100,
        "handle": "sample",
        "title": "Sample",
        "product_type": "Food",
        "tags": [],
        "images": [
            {"id": 1, "src": "https://cdn.shopify.com/lead.jpg"},
            {"id": 2, "src": "https://cdn.shopify.com/variant.jpg"},
        ],
        "variants": [
            {
                "id": 201,
                "title": "Red",
                "price": "10.00",
                "compare_at_price": None,
                "available": True,
                "image_id": 2,
                "barcode": None,
                "sku": None,
            },
            {
                "id": 202,
                "title": "Blue",
                "price": "11.00",
                "compare_at_price": None,
                "available": True,
                "image_id": None,
                "barcode": None,
                "sku": None,
            },
        ],
    }

    result = collect(SHOPS["asaks"], FakeClient(source), [], max_pages=2)

    assert [product.source_image_url for product in result.products] == [
        "https://cdn.shopify.com/variant.jpg",
        "https://cdn.shopify.com/lead.jpg",
    ]
    assert result.image_count == 2
    assert result.image_coverage_rate == 1.0


def test_shopify_accepts_featured_image_before_image_id() -> None:
    source = {
        "id": 100,
        "handle": "sample",
        "title": "Sample",
        "product_type": "Food",
        "tags": [],
        "images": [{"id": 1, "src": "https://cdn.shopify.com/lead.jpg"}],
        "variants": [
            {
                "id": 201,
                "title": "Default Title",
                "price": "10.00",
                "compare_at_price": None,
                "available": True,
                "image_id": 1,
                "featured_image": {"src": "https://cdn.shopify.com/featured.jpg"},
                "barcode": None,
                "sku": None,
            }
        ],
    }

    result = collect(SHOPS["1004"], FakeClient(source), [], max_pages=2)

    assert result.products[0].source_image_url == "https://cdn.shopify.com/featured.jpg"


class SignalClient:
    """`products.json` · `collections.json` · 컬렉션별 상품을 함께 흉내낸다.

    이 저장소 방식대로 목킹 라이브러리 없이 손으로 만든다.
    """

    def __init__(self, products, collections=None, collection_products=None, fail=()):
        self.products = products
        self.collections = collections or []
        self.collection_products = collection_products or {}
        self.fail = set(fail)
        self.urls = []

    def get(self, url: str):
        self.urls.append(url)
        for marker in self.fail:
            if marker in url:
                raise RuntimeError("404 Client Error: NOT FOUND")
        if "/collections.json" in url:
            return SimpleNamespace(json=lambda: {"collections": self.collections})
        if "/collections/" in url:
            handle = url.split("/collections/")[1].split("/")[0]
            page = int(url.split("page=")[1]) if "page=" in url else 1
            items = self.collection_products.get(handle, []) if page == 1 else []
            return SimpleNamespace(json=lambda: {"products": [{"id": i} for i in items]})
        page = int(url.split("page=")[1].split("&")[0]) if "page=" in url else 1
        items = self.products if page == 1 else []
        return SimpleNamespace(json=lambda: {"products": items})


class ProductPageClient(SignalClient):
    """숫자 pagination 도중 같은 Shopify 행이 다시 나타나는 상황."""

    def __init__(self, pages):
        super().__init__([])
        self.pages = pages

    def get(self, url: str):
        if "/collections" in url:
            return super().get(url)
        page = int(url.split("page=")[1].split("&")[0])
        return SimpleNamespace(json=lambda: {"products": self.pages.get(page, [])})


def _source(product_id=100, product_type="Food", tags=None):
    return {
        "id": product_id,
        "handle": f"item-{product_id}",
        "title": f"Item {product_id}",
        "product_type": product_type,
        "tags": tags if tags is not None else [],
        "images": [],
        "variants": [
            {
                "id": product_id + 1,
                "title": "Default Title",
                "price": "10.00",
                "compare_at_price": None,
                "available": True,
                "barcode": None,
                "sku": None,
            }
        ],
    }


def _run(client, definitions=None):
    return collect(SHOPS["asaks"], client, definitions or [], max_pages=2)


def test_shopify_ignores_an_identical_row_repeated_across_pages() -> None:
    """페이지 경계가 움직여 완전히 같은 상품이 재등장해도 매장 전체를 버리지 않는다."""
    source = _source(product_id=100)
    result = _run(ProductPageClient({1: [source], 2: [source]}))

    assert len(result.products) == 1
    assert result.discovered_count == 1
    assert any(
        "ignored_exact_duplicate_rows=1" in warning
        and "asaks:100:101" in warning
        for warning in result.warnings
    ), result.warnings


def test_shopify_does_not_hide_a_conflicting_repeated_row() -> None:
    """같은 ID의 가격·재고가 다르면 임의로 하나를 고르지 않고 기존 검증이 막는다."""
    first = _source(product_id=100)
    changed = _source(product_id=100)
    changed["variants"][0]["price"] = "11.00"
    result = _run(ProductPageClient({1: [first], 2: [changed]}))

    assert len(result.products) == 2
    try:
        validate_result(SHOPS["asaks"], result)
    except ValidationError as error:
        assert "duplicate record ids" in str(error)
    else:
        raise AssertionError("내용이 다른 중복 행을 검증이 거부해야 한다")


def test_new_source_fields_default_to_unknown() -> None:
    """어댑터가 설정하지 않으면 `None` 이다 = 그 신호를 수집하지 않았다.

    옛 JSON 을 읽는 경로를 검사하는 것이 아니라 기본값 계약을 고정한다.
    직렬화에서 빠지는지는 아래 `_omits_the_three_fields` 가 본다.
    """
    from scraper.models import Product

    product = Product("1", None, None, "n", "n", 1.0, None, "in_stock", "https://x/1")
    assert product.source_product_type is None
    assert product.source_tags is None
    assert product.source_collections is None


def test_a_non_shopify_product_omits_the_three_fields() -> None:
    """필드가 없다 = 이 어댑터는 그 신호를 수집하지 않는다.

    빈 값을 적으면 "확인했는데 없음" 과 구분되지 않는다. 그 구분은 나중에
    분류 신뢰도를 계산할 때 필요하다.
    """
    from scraper.models import Product

    payload = Product("1", None, None, "n", "n", 1.0, None, "in_stock", "https://x/1").to_dict()
    for name in Product.OPTIONAL_SOURCE_FIELDS:
        assert name not in payload, f"{name} 이 미수집 매장 JSON 에 들어갔다"


def test_shopify_records_an_empty_original_explicitly() -> None:
    """확인했는데 원본이 비어 있었다는 것도 기록으로 남긴다."""
    client = SignalClient([_source(product_type="", tags=[])])
    payload = _run(client).products[0].to_dict()

    assert payload["source_product_type"] == ""
    assert payload["source_tags"] == []
    assert payload["source_collections"] == []

    # 원본에 키가 아예 없는 경우도 "확인했는데 없음" 이다. Shopify 를 돌았으니
    # 미수집이 아니다. None 으로 두면 JSON 에서 빠져 미수집과 뒤섞인다.
    bare = _source()
    bare.pop("product_type")
    bare.pop("tags")
    payload = _run(SignalClient([bare])).products[0].to_dict()
    for name in ("source_product_type", "source_tags", "source_collections"):
        assert name in payload, f"{name} 이 빠졌다 — 미수집과 구분되지 않는다"
    assert payload["source_product_type"] == ""
    assert payload["source_tags"] == []


def test_shopify_splits_the_three_signals() -> None:
    client = SignalClient(
        [_source(product_type="Instant Noodles", tags=["New", "Spicy"])],
        collections=[{"handle": "ramen", "title": "Ramen"}, {"handle": "best", "title": "Best Seller"}],
        collection_products={"ramen": [100], "best": [100]},
    )
    product = _run(client).products[0]

    assert product.source_product_type == "Instant Noodles"
    assert product.source_tags == ["New", "Spicy"]
    assert product.source_collections == ["Best Seller", "Ramen"]


def test_source_categories_keep_their_current_meaning() -> None:
    """`source_categories` 는 분류기가 지금 소비하는 라이브 전선이다.

    product_type + tags 그대로 둔다. tags 의 `New` 오염 제거와 collections
    반영은 새 분류기를 만들어 dry-run 으로 검증한 뒤에 할 일이다. 여기서
    바꾸면 다음 일일 수집에서 실제 카테고리가 바뀐다.
    """
    client = SignalClient(
        [_source(product_type="Instant Noodles", tags=["New"])],
        collections=[{"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [100]},
    )
    product = _run(client).products[0]

    assert product.source_categories == ["Instant Noodles", "New"]
    assert "Ramen" not in product.source_categories, "컬렉션은 분류 전선에 넣지 않는다"


# ── 컬렉션 신호의 네 경로.
#
# `unknown(None)` 과 `checked-empty([])` 를 나누는 것이 이 필드의 존재 이유다.
# 실패 경로에서 빈 리스트를 저장하면 "확인했는데 컬렉션이 없다" 로 읽혀 그
# 구분이 무너진다. 네 경로를 각각 고정한다.


def test_a_complete_crawl_with_no_membership_records_an_empty_list() -> None:
    """전부 돌았고 소속이 없다 = 확인 완료, 값 없음."""
    client = SignalClient(
        [_source()],
        collections=[{"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [999]},   # 이 상품은 어디에도 없다
    )
    product = _run(client).products[0]

    assert product.source_collections == []
    assert product.to_dict()["source_collections"] == []


def test_a_complete_crawl_with_membership_records_the_titles() -> None:
    client = SignalClient(
        [_source()],
        collections=[{"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [100]},
    )
    assert _run(client).products[0].source_collections == ["Ramen"]


def test_a_failed_collections_list_leaves_the_signal_unknown() -> None:
    """목록 자체를 못 받았다 = 확인 실패이지 "컬렉션 없음" 이 아니다.

    빈 리스트로 저장하면 다음 단계가 그 상품에 컬렉션이 없다고 믿는다.
    상품 수집은 그대로 성공해야 한다 — shinsunmi 에서 카테고리 링크 하나가
    404 라 989개 수집이 통째로 실패한 적이 있다.
    """
    client = SignalClient([_source()], fail={"/collections.json"})
    result = _run(client)

    assert len(result.products) == 1, "상품 수집은 계속돼야 한다"
    assert result.products[0].source_collections is None
    assert "source_collections" not in result.products[0].to_dict()

    failed = [w for w in result.warnings if "collections.json failed" in w]
    assert failed, result.warnings
    assert "https://asaksuae.com/collections.json?limit=250" in failed[0]
    assert any("unknown for this run" in w for w in result.warnings), result.warnings


def test_one_broken_collection_page_leaves_the_whole_run_unknown() -> None:
    """부분 결과를 완전한 값처럼 저장하지 않는다.

    성공한 컬렉션만 담긴 결과는 "이 상품은 Ramen 에만 속한다" 로 읽힌다.
    실제로는 Broken 에 속했는지 알 수 없다. 다음 수집이 성공하면 채워진다.
    """
    client = SignalClient(
        [_source()],
        collections=[{"handle": "broken", "title": "Broken"}, {"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [100]},
        fail={"/collections/broken/"},
    )
    result = _run(client)

    assert result.products[0].source_collections is None, "부분 결과를 저장하면 안 된다"
    failed = [w for w in result.warnings if "collection pages failed" in w]
    assert failed, result.warnings
    # 어느 페이지가 깨졌는지 바로 재현할 수 있어야 한다.
    assert "https://asaksuae.com/collections/broken/products.json?limit=250&page=1" in failed[0]


def test_a_collection_only_product_is_not_added() -> None:
    """products.json 이 상품 집합의 정본이다. 컬렉션에만 있는 상품은 세기만 한다."""
    client = SignalClient(
        [_source(product_id=100)],
        collections=[{"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [100, 999]},
    )
    result = _run(client)

    assert [p.source_product_id for p in result.products] == ["100"]
    assert any("collection_only_count=1" in w for w in result.warnings), result.warnings
    assert any("ids=999" in w for w in result.warnings), "어떤 상품인지 남겨야 한다"


def test_signal_coverage_is_logged() -> None:
    client = SignalClient(
        [_source(product_id=100), _source(product_id=200)],
        collections=[{"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [100]},
    )
    result = _run(client)

    assert any("source_collection_products 1/2 rows 1/2" in w for w in result.warnings), result.warnings


def test_the_new_signals_do_not_change_the_live_categories() -> None:
    import json
    from pathlib import Path

    definitions = json.loads(
        (Path(__file__).resolve().parents[1] / "config/categories.json").read_text(encoding="utf-8")
    )
    source = _source(product_type="Instant Noodles", tags=["New"])

    without = collect(SHOPS["asaks"], SignalClient([source]), definitions, max_pages=2).products[0]
    with_signal = collect(
        SHOPS["asaks"],
        SignalClient(
            [source],
            collections=[{"handle": "ramen", "title": "Ramen"}],
            collection_products={"ramen": [100]},
        ),
        definitions,
        max_pages=2,
    ).products[0]

    assert with_signal.source_collections == ["Ramen"], "신호는 저장돼야 한다"
    assert with_signal.category_ids == without.category_ids, (
        f"원본 신호가 라이브 카테고리를 바꾸면 안 된다: "
        f"{without.category_ids} → {with_signal.category_ids}"
    )


def test_coverage_separates_products_from_variant_rows() -> None:
    """Shopify 상품 하나가 variant 수만큼 서비스 행이 된다.

    asaks 는 상품 약 575개가 행 590개다. 한 숫자만 적으면 나중에 읽는 사람이
    어느 쪽인지 알 수 없다.
    """
    two_variants = _source(product_id=100)
    two_variants["variants"].append(
        {
            "id": 102,
            "title": "Large",
            "price": "20.00",
            "compare_at_price": None,
            "available": True,
            "barcode": None,
            "sku": None,
        }
    )
    client = SignalClient(
        [two_variants, _source(product_id=300)],
        collections=[{"handle": "ramen", "title": "Ramen"}],
        collection_products={"ramen": [100]},
    )
    result = _run(client)

    assert len(result.products) == 3, "상품 2개가 행 3개가 된다"
    coverage = [w for w in result.warnings if "source_collection_products" in w]
    assert coverage, result.warnings
    assert "source_collection_products 1/2 rows 2/3" in coverage[0], coverage[0]
