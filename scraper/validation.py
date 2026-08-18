from __future__ import annotations

from typing import Any, Dict, List, Optional

from scraper.models import CollectionResult, Product
from scraper.shops import ShopConfig


MIN_PRICE_SUCCESS_RATE = 0.95
MAX_PRODUCT_DROP_RATE = 0.30


class ValidationError(RuntimeError):
    pass


def validate_result(
    config: ShopConfig,
    result: CollectionResult,
    previous: Optional[Dict[str, Any]] = None,
) -> None:
    errors: List[str] = []
    if result.discovered_count <= 0:
        errors.append("discovered zero products")
    if not result.products:
        errors.append("parsed zero products")
    if len(result.products) < config.min_product_count:
        errors.append(
            f"catalogue coverage regression: {len(result.products)} product(s) "
            f"< expected minimum {config.min_product_count}"
        )
    if result.price_success_rate < MIN_PRICE_SUCCESS_RATE:
        errors.append(
            f"price parse rate {result.price_success_rate:.1%} < {MIN_PRICE_SUCCESS_RATE:.0%} "
            f"({result.price_success_count}/{result.discovered_count})"
        )
    if result.page_count < config.min_populated_pages:
        errors.append(
            f"pagination regression: {result.page_count} populated page(s) "
            f"< expected {config.min_populated_pages}"
        )

    ids = [product.record_id(config.id) for product in result.products]
    duplicates = sorted({record_id for record_id in ids if ids.count(record_id) > 1})
    if duplicates:
        errors.append(f"duplicate record ids: {duplicates[:5]}")

    for product in result.products:
        errors.extend(_validate_product(config.id, product))

    if previous:
        previous_count = int(previous.get("meta", {}).get("product_count", 0))
        if previous_count > 0:
            drop_rate = 1 - (len(result.products) / previous_count)
            if drop_rate >= MAX_PRODUCT_DROP_RATE:
                errors.append(
                    f"product count dropped {drop_rate:.1%}: {previous_count} -> {len(result.products)}"
                )

    if errors:
        raise ValidationError(f"{config.id}: " + "; ".join(errors[:20]))


def validate_saved_shop(payload: Dict[str, Any]) -> None:
    shop = payload.get("meta", {}).get("shop")
    products = payload.get("products")
    if not shop or not isinstance(products, list) or not products:
        raise ValidationError("saved shop file is missing shop metadata or products")
    seen = set()
    for raw in products:
        variant = raw.get("source_variant_id") or "_"
        record_id = f"{shop}:{raw.get('source_product_id')}:{variant}"
        if record_id in seen:
            raise ValidationError(f"{shop}: duplicate saved record {record_id}")
        seen.add(record_id)
        price = raw.get("price")
        if price is not None and (not isinstance(price, (int, float)) or price <= 0):
            raise ValidationError(f"{shop}: invalid AED price for {record_id}: {price!r}")


def _validate_product(shop: str, product: Product) -> List[str]:
    errors = []
    record_id = product.record_id(shop)
    if not product.source_product_id:
        errors.append("missing source_product_id")
    if not product.name_raw or not product.name_clean:
        errors.append(f"{record_id}: missing product name")
    if not product.url.startswith("http"):
        errors.append(f"{record_id}: invalid URL")
    if product.availability not in {"in_stock", "out_of_stock", "unknown"}:
        errors.append(f"{record_id}: invalid availability {product.availability!r}")
    if product.price is not None and product.price <= 0:
        errors.append(f"{record_id}: non-positive price")
    return errors
