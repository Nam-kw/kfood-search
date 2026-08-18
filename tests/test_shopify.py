from types import SimpleNamespace

from scraper.adapters.shopify import collect
from scraper.shops import SHOPS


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
