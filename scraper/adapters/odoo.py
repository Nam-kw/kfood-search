from __future__ import annotations

import re
from typing import Dict, Optional, Set
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scraper.http import HttpClient
from scraper.models import CollectionResult, Product
from scraper.normalize import classify_categories, extract_gtin, parse_price
from scraper.shops import ShopConfig


TRAILING_ID_RE = re.compile(r"-(\d+)$")


def collect(
    config: ShopConfig,
    client: HttpClient,
    category_definitions: list,
    max_pages: int = 200,
) -> CollectionResult:
    by_id: Dict[str, Product] = {}
    discovered_ids: Set[str] = set()
    page_count = 0
    warnings = []

    # This deployment treats page=1 as the first page; page=0 aliases page=1.
    for page in range(1, max_pages + 1):
        soup = BeautifulSoup(client.get(f"{config.base_url}/shop?page={page}").text, "html.parser")
        cards = soup.select("form.oe_product_cart")
        if not cards:
            break
        page_ids: Set[str] = set()
        for card in cards:
            template_input = card.select_one('input[name="product_template_id"]')
            if template_input and template_input.get("value"):
                page_ids.add(str(template_input.get("value")))
            product = parse_card(config, card, category_definitions)
            if product is None or product.source_product_id in by_id:
                continue
            page_ids.add(product.source_product_id)
            by_id[product.source_product_id] = product
        new_ids = page_ids - discovered_ids
        discovered_ids.update(page_ids)
        if new_ids:
            page_count += 1
        if not new_ids:
            break
    else:
        warnings.append(f"reached max_pages={max_pages}")

    products = list(by_id.values())
    return CollectionResult(config.id, products, len(discovered_ids), page_count, warnings)


def parse_card(
    config: ShopConfig,
    card: Tag,
    category_definitions: list,
) -> Optional[Product]:
    anchor = card.select_one("h2.o_wsale_products_item_title a")
    if anchor is None:
        return None
    name = anchor.get_text(" ", strip=True) or card.get("aria-label", "").strip()
    href = anchor.get("href") or ""
    template_input = card.select_one('input[name="product_template_id"]')
    product_id = template_input.get("value") if template_input else None
    if not product_id:
        match = TRAILING_ID_RE.search(href.rstrip("/"))
        product_id = match.group(1) if match else None
    if not product_id or not name:
        return None

    price_node = card.select_one(".product_price .oe_currency_value")
    price = parse_price(price_node.get_text(" ", strip=True) if price_node else "")
    text = card.get_text(" ", strip=True).lower()
    if "out of stock" in text:
        availability = "out_of_stock"
    elif card.select_one("button.a-submit"):
        availability = "in_stock"
    else:
        availability = "unknown"

    return Product(
        source_product_id=str(product_id),
        source_variant_id=None,
        variant_name=None,
        name_raw=name,
        name_clean=name,
        price=price,
        compare_at_price=None,
        availability=availability,
        url=urljoin(config.base_url, href),
        source_image_url=_extract_image_url(config, card),
        source_categories=[],
        category_ids=classify_categories(name, [], category_definitions, shop=config.id),
        gtin_candidate=extract_gtin(href),
        price_status="valid" if price is not None else "missing",
    )


def _extract_image_url(config: ShopConfig, card: Tag) -> Optional[str]:
    selectors = (
        "img[itemprop='image']",
        ".oe_product_image img",
        ".o_wsale_product_image img",
        "img[src*='/web/image/']",
    )
    attributes = ("data-src", "data-lazy-src", "src")
    for selector in selectors:
        for image in card.select(selector):
            for attribute in attributes:
                candidate = str(image.get(attribute) or "").strip()
                if not candidate or candidate.startswith("data:"):
                    continue
                lowered = candidate.lower()
                if any(marker in lowered for marker in ("placeholder", "loading", "transparent")):
                    continue
                return urljoin(f"{config.base_url}/", candidate)
    return None
