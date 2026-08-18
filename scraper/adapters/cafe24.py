from __future__ import annotations

import json
import re
from typing import Dict, Optional, Set
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scraper.http import HttpClient
from scraper.models import CollectionResult, Product
from scraper.normalize import (
    classify_categories,
    extract_metadata,
    has_explicit_free_promotion,
    parse_price,
)
from scraper.shops import ShopConfig


PRODUCT_ID_RE = re.compile(r"anchorBoxId_(\d+)")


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

    for category in config.categories:
        category_key = f"cate_no:{category}"
        category_label = category_key
        for page in range(1, max_pages + 1):
            url = f"{config.base_url}/product/list.html?cate_no={category}&page={page}"
            soup = BeautifulSoup(client.get(url).text, "html.parser")
            cards = soup.select('li[id^="anchorBoxId_"]')
            if not cards:
                break

            category_label = _extract_category_name(soup) or category_label

            page_ids = {
                match.group(1)
                for card in cards
                if (match := PRODUCT_ID_RE.search(card.get("id", "")))
            }
            new_ids = page_ids - discovered_ids
            discovered_ids.update(page_ids)
            if new_ids:
                page_count += 1
            for card in cards:
                parsed = parse_card(config, card, category_label, category_definitions)
                if parsed is None:
                    continue
                existing = by_id.get(parsed.source_product_id)
                if existing:
                    if not existing.source_image_url and parsed.source_image_url:
                        existing.source_image_url = parsed.source_image_url
                    existing.source_categories = sorted(
                        set(existing.source_categories + parsed.source_categories)
                    )
                    existing.category_ids = sorted(set(existing.category_ids + parsed.category_ids))
                    continue
                by_id[parsed.source_product_id] = parsed

            # Cafe24 may repeat recommendation blocks after the final real page.
            if not new_ids:
                break
        else:
            warnings.append(f"category {category} reached max_pages={max_pages}")

    # A product can appear in both a generic promotion category and its real
    # catalogue category. Classifying each appearance independently can leave
    # the fallback `other` next to a real category after the records are merged.
    # Reclassify once from the complete source-category set instead.
    products = list(by_id.values())
    for product in products:
        product.source_categories = sorted(set(product.source_categories))
        product.category_ids = classify_categories(
            product.name_clean,
            product.source_categories,
            category_definitions,
            shop=config.id,
        )
    return CollectionResult(config.id, products, len(discovered_ids), page_count, warnings)


def parse_card(
    config: ShopConfig,
    card: Tag,
    source_category: str,
    category_definitions: list,
) -> Optional[Product]:
    match = PRODUCT_ID_RE.search(card.get("id", ""))
    if not match:
        return None
    product_id = match.group(1)

    name_anchor = card.select_one("strong.name a, p.name a")
    if name_anchor is None:
        return None
    name_raw = _visible_anchor_text(name_anchor)
    if not name_raw:
        return None

    href = name_anchor.get("href") or ""
    url = urljoin(config.base_url, href)
    name_clean, expiry_date, promotion, gtin = extract_metadata(name_raw)

    price = _extract_price(config.id, card)
    compare_at = _extract_compare_at(card)
    card_text = card.get_text(" ", strip=True)
    explicit_free = price is None and has_explicit_free_promotion(card_text)
    price_status = "explicit_free_promotion" if explicit_free else ("valid" if price else "missing")
    availability = _extract_availability(card)
    categories = classify_categories(
        name_clean, [source_category], category_definitions, shop=config.id
    )

    return Product(
        source_product_id=product_id,
        source_variant_id=None,
        variant_name=None,
        name_raw=name_raw,
        name_clean=name_clean,
        price=price,
        compare_at_price=compare_at,
        availability=availability,
        url=url,
        source_image_url=_extract_image_url(config, card),
        source_categories=[source_category],
        category_ids=categories,
        expiry_date=expiry_date,
        promotion_label=promotion,
        gtin_candidate=gtin,
        price_status=price_status,
    )


def _extract_image_url(config: ShopConfig, card: Tag) -> Optional[str]:
    selectors = (
        ".thumbnail a img",
        ".prdImg a img",
        ".image a img",
        "a[href*='/product/'] img",
    )
    attributes = ("ec-data-src", "data-src", "data-original", "src")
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


def _visible_anchor_text(anchor: Tag) -> str:
    spans = [
        span.get_text(" ", strip=True)
        for span in anchor.find_all("span", recursive=False)
        if "displaynone" not in span.get("class", []) and "title" not in span.get("class", [])
    ]
    return (spans[-1] if spans else anchor.get_text(" ", strip=True)).strip()


def _extract_price(shop: str, card: Tag) -> Optional[float]:
    if shop == "dkj":
        parsed = parse_price(card.get("data-price", ""))
        if parsed is not None:
            return parsed

    selectors = {
        "onemart": (".price_wp .price", ".spec .product_price"),
        "dkj": (".spec .product_price", ".prd-price"),
        "hmart": (".spec li",),
    }
    for selector in selectors.get(shop, (".spec li",)):
        for element in card.select(selector):
            text = element.get_text(" ", strip=True)
            if "AED" in text.upper() or "DHS" in text.upper() or shop == "dkj":
                parsed = parse_price(text)
                if parsed is not None:
                    return parsed
    return None


def _extract_compare_at(card: Tag) -> Optional[float]:
    for element in card.select("strike, .product_custom"):
        price = parse_price(element.get_text(" ", strip=True))
        if price is not None:
            return price
    return None


def _extract_availability(card: Tag) -> str:
    text = card.get_text(" ", strip=True).lower()
    alts = " ".join(image.get("alt", "") for image in card.select("img")).lower()
    classes = " ".join(card.get("class", [])).lower()
    combined = " ".join([text, alts, classes])
    if any(marker in combined for marker in ("out-of-stock", "out of stock", "soldout", "sold out")):
        return "out_of_stock"
    if card.select_one(".cart, img[alt*='Add to cart'], img[alt*='장바구니']"):
        return "in_stock"
    return "unknown"


def _extract_category_name(soup: BeautifulSoup) -> Optional[str]:
    raw_html = str(soup)
    match = re.search(r'"category_name"\s*:\s*"((?:\\.|[^"\\])*)"', raw_html)
    if match:
        try:
            value = json.loads(f'"{match.group(1)}"').strip()
            if value:
                return value
        except json.JSONDecodeError:
            pass
    if soup.title:
        title = soup.title.get_text(" ", strip=True)
        value = title.split(" - ", 1)[0].strip()
        if value and value.lower() not in {"cafe24", "403 forbidden"}:
            return value
    return None
