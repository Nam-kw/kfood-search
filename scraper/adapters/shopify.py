from __future__ import annotations

from typing import Any, List, Optional
from urllib.parse import urlencode

from scraper.http import HttpClient
from scraper.models import CollectionResult, Product
from scraper.normalize import classify_categories, normalize_gtin
from scraper.shops import ShopConfig


def collect(
    config: ShopConfig,
    client: HttpClient,
    category_definitions: list,
    max_pages: int = 100,
) -> CollectionResult:
    products: List[Product] = []
    page_count = 0

    for page in range(1, max_pages + 1):
        query = urlencode({"limit": 250, "page": page})
        payload = client.get(f"{config.base_url}/products.json?{query}").json()
        source_products = payload.get("products", [])
        if not source_products:
            break
        page_count += 1

        for source in source_products:
            source_categories = [
                value
                for value in [source.get("product_type"), *source.get("tags", [])]
                if value
            ]
            for variant in source.get("variants", []):
                variant_name = variant.get("title")
                if variant_name == "Default Title":
                    variant_name = None
                display_name = source.get("title", "").strip()
                search_name = " ".join(filter(None, [display_name, variant_name]))
                price = _positive_float(variant.get("price"))
                compare_at = _positive_float(variant.get("compare_at_price"))
                url = f"{config.base_url}/products/{source['handle']}?variant={variant['id']}"
                products.append(
                    Product(
                        source_product_id=str(source["id"]),
                        source_variant_id=str(variant["id"]),
                        variant_name=variant_name,
                        name_raw=display_name,
                        name_clean=display_name,
                        price=price,
                        compare_at_price=compare_at,
                        availability="in_stock" if variant.get("available") else "out_of_stock",
                        url=url,
                        source_image_url=_variant_image_url(source, variant),
                        source_categories=source_categories,
                        category_ids=classify_categories(
                            search_name, source_categories, category_definitions, shop=config.id
                        ),
                        gtin_candidate=normalize_gtin(variant.get("barcode") or variant.get("sku")),
                        price_status="valid" if price is not None else "missing",
                    )
                )

    return CollectionResult(config.id, products, len(products), page_count)


def _variant_image_url(source: dict, variant: dict) -> Optional[str]:
    """Prefer an option-specific image and fall back to the product lead image."""
    featured = variant.get("featured_image")
    if isinstance(featured, dict):
        url = _image_src(featured)
        if url:
            return url

    image_id = variant.get("image_id")
    images = source.get("images") or []
    if image_id is not None:
        for image in images:
            if isinstance(image, dict) and str(image.get("id")) == str(image_id):
                url = _image_src(image)
                if url:
                    return url

    for image in images:
        url = _image_src(image)
        if url:
            return url

    return _image_src(source.get("image"))


def _image_src(image: Any) -> Optional[str]:
    if isinstance(image, str):
        value = image.strip()
    elif isinstance(image, dict):
        value = str(image.get("src") or image.get("url") or "").strip()
    else:
        return None
    return value if value.startswith(("https://", "http://")) else None


def _positive_float(value: object) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None
