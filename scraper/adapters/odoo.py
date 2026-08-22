from __future__ import annotations

import re
from typing import Dict, List, Optional, Set
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scraper.http import HttpClient
from scraper.models import CollectionResult, Product
from scraper.normalize import classify_categories, extract_gtin, parse_price
from scraper.shops import ShopConfig


TRAILING_ID_RE = re.compile(r"-(\d+)$")

# 같은 카테고리가 여러 slug 로 노출된다.
#   /shop/category/household-daily-goods-9
#   /shop/category/korean-household-daily-goods-dubai-9
# 링크 39개가 실제로는 그보다 적은 카테고리다. 끝의 id 로 중복을 없앤다.
CATEGORY_HREF_RE = re.compile(r"^/shop/category/(?P<slug>[^/?#]+?)-(?P<id>\d+)/?$")


def card_product_id(card: Tag) -> Optional[str]:
    """카드에서 상품 id 를 뽑는다.

    `parse_card` 와 카테고리 수집이 **같은 규칙**을 써야 한다. 다르면 카테고리
    라벨이 엉뚱한 상품에 붙거나 아무 데도 안 붙는다.
    """
    template_input = card.select_one('input[name="product_template_id"]')
    value = template_input.get("value") if template_input else None
    if value:
        return str(value)
    anchor = card.select_one("h2.o_wsale_products_item_title a")
    href = (anchor.get("href") if anchor else "") or ""
    match = TRAILING_ID_RE.search(href.split("?")[0].rstrip("/"))
    return match.group(1) if match else None


def _category_links(soup: BeautifulSoup) -> Dict[str, str]:
    """`/shop` 의 카테고리 내비게이션을 읽는다. 반환은 {경로: 표시 이름}.

    표시 이름은 매장이 쓴 문자열 그대로다. `Non-Muslim` 이나 `Promotion` 도
    그대로 보존한다 — 이번 단계에서는 원본 신호일 뿐이고 halal_status 나
    promotion 으로 바꾸지 않는다.
    """
    by_category_id: Dict[str, str] = {}
    links: Dict[str, str] = {}
    for anchor in soup.select('a[href*="/shop/category/"]'):
        href = (anchor.get("href") or "").split("?")[0]
        match = CATEGORY_HREF_RE.match(href)
        label = anchor.get_text(" ", strip=True)
        if not match or not label:
            continue
        category_id = match.group("id")
        if category_id in by_category_id:
            continue
        by_category_id[category_id] = label
        links[href.rstrip("/")] = label
    return links


def _collect_category_labels(
    config: ShopConfig,
    client: HttpClient,
    links: Dict[str, str],
    max_pages: int,
    failures: List[str],
) -> Dict[str, Set[str]]:
    """카테고리 페이지를 돌며 {상품 id: 원본 카테고리 이름들} 을 만든다.

    **상품을 새로 만들지 않는다.** `/shop` 전량 수집이 진실의 원천이고 여기서는
    신호만 덧붙인다. 카테고리 페이지에만 있는 상품은 상품 수를 바꾸므로 붙이지
    않고 호출자가 센다.
    """
    labels: Dict[str, Set[str]] = {}
    for path, label in links.items():
        seen_here: Set[str] = set()
        for page in range(1, max_pages + 1):
            url = f"{config.base_url}{path}" if page == 1 else f"{config.base_url}{path}/page/{page}"
            try:
                body = client.get(url).text
            except Exception as error:  # noqa: BLE001
                # 죽은 카테고리 링크 하나가 매장 전체 수집을 죽이면 안 된다.
                # 실측에서 내비에 있는 `fruits-vegetables-21` 이 404 였고, 그
                # 한 건이 989개 수집을 통째로 실패시켰다. 신호를 덧붙이는
                # 작업은 본 수집의 성패를 바꾸지 않는다.
                failures.append(f"{path}: {type(error).__name__}")
                break
            soup = BeautifulSoup(body, "html.parser")
            cards = soup.select("form.oe_product_cart")
            if not cards:
                break
            page_ids = {card_product_id(card) for card in cards}
            page_ids.discard(None)
            # 마지막 페이지를 넘어가면 Odoo 가 같은 목록을 다시 준다. 새 id 가
            # 없으면 멈춘다. 페이지 수를 미리 파싱하는 것보다 견고하다.
            if not page_ids - seen_here:
                break
            seen_here |= page_ids
            for product_id in page_ids:
                labels.setdefault(str(product_id), set()).add(label)
    return labels


def collect(
    config: ShopConfig,
    client: HttpClient,
    category_definitions: list,
    max_pages: int = 200,
) -> CollectionResult:
    by_id: Dict[str, Product] = {}
    discovered_ids: Set[str] = set()
    category_links: Dict[str, str] = {}
    page_count = 0
    warnings = []

    # This deployment treats page=1 as the first page; page=0 aliases page=1.
    for page in range(1, max_pages + 1):
        soup = BeautifulSoup(client.get(f"{config.base_url}/shop?page={page}").text, "html.parser")
        if page == 1:
            # 카테고리 내비게이션은 첫 페이지에서 한 번만 읽는다.
            category_links = _category_links(soup)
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

    # 이 매장은 `/shop` 목록에 카테고리를 싣지 않는다. 예전에는 그래서
    # source_categories 가 비어 있었고 989개 전부를 이름만으로 분류했다.
    # 카테고리 페이지를 따로 돌아 원본 신호를 덧붙인다.
    if category_links:
        failures: List[str] = []
        labels = _collect_category_labels(config, client, category_links, max_pages, failures)
        if failures:
            warnings.append(f"{len(failures)} category pages failed: {', '.join(failures)}")

        # `/shop` 전량 수집이 **상품 집합의 정본**이다. 카테고리 페이지는 기존
        # 상품에 라벨만 덧붙인다. 여기서만 보이는 상품을 추가하면 상품 수가
        # 말없이 늘고, 그 상품에는 가격·재고·이미지가 없다.
        category_only: List[str] = []
        for product_id, names in sorted(labels.items()):
            product = by_id.get(product_id)
            if product is None:
                category_only.append(product_id)
                continue
            product.source_categories = sorted(set(product.source_categories) | names)
        if category_only:
            warnings.append(
                f"category_only_count={len(category_only)} ids={','.join(category_only)}"
            )

        # **category_ids 를 다시 계산하지 않는다.**
        #
        # 이번 단계는 원본 신호 수집만이다. 여기서 재분류하면 다음 cron 이
        # 도는 순간 라이브 카테고리가 말없이 바뀐다. 새 신호로 분류를 바꾸는
        # 것은 분류기를 따로 만들어 dry-run 으로 검증한 뒤에 할 일이다.
        # 지금은 이름 기반 category_ids 를 그대로 둔다.
        with_signal = sum(1 for product in products if product.source_categories)
        warnings.append(
            f"source_categories {with_signal}/{len(products)} "
            f"from {len(category_links)} categories"
        )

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
    product_id = card_product_id(card)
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
