from __future__ import annotations

import pytest

from scraper.models import CollectionResult, Product
from scraper.shops import SHOPS
from scraper.validation import ValidationError, validate_result


def _product(product_id: str) -> Product:
    return Product(
        source_product_id=product_id,
        source_variant_id=None,
        variant_name=None,
        name_raw=f"Product {product_id}",
        name_clean=f"Product {product_id}",
        price=1.0,
        compare_at_price=None,
        availability="in_stock",
        url=f"https://example.com/products/{product_id}",
    )


def test_hmart_uses_catalogue_categories_not_only_promotions() -> None:
    categories = set(SHOPS["hmart"].categories)

    assert {33, 34, 65, 69}.issubset(categories)
    assert 45 in categories
    assert categories.isdisjoint({79, 83})
    assert len(categories) == 46


def test_hmart_rejects_implausibly_small_first_collection() -> None:
    products = [_product(str(index)) for index in range(11)]
    result = CollectionResult(
        shop="hmart",
        products=products,
        discovered_count=len(products),
        page_count=1,
    )

    with pytest.raises(ValidationError, match="catalogue coverage regression"):
        validate_result(SHOPS["hmart"], result)
