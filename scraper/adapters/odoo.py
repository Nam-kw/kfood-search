from __future__ import annotations

import re
from typing import Dict, List, Optional, Set
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scraper.http import HttpClient
from scraper.localized import (
    END_EMPTY_PAGE,
    END_NO_NEW_IDS,
    STOP_MAX_PAGES,
    STOP_PAGE_FAILED,
    STOP_UNRECOGNIZED,
    LocalizedFetch,
    clean_name,
)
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
    anchor = card_anchor(card)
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


def card_anchor(card: Tag) -> Optional[Tag]:
    """상품명과 링크가 걸린 앵커. **선택자는 여기 한 곳에만 둔다.**

    캐논 파서와 현지화 수집기가 선택자를 각자 들고 있으면, 매장이 마크업을
    바꾸는 날 한쪽만 고쳐진다. 그러면 한국어 이름이 조용히 사라지거나 엉뚱한
    텍스트가 상품명이 된다.
    """
    return card.select_one("h2.o_wsale_products_item_title a")


def card_name(card: Tag) -> str:
    """카드에서 상품명을 뽑는다. 캐논과 현지화가 같은 규칙을 쓴다."""
    anchor = card_anchor(card)
    if anchor is None:
        return ""
    return anchor.get_text(" ", strip=True) or card.get("aria-label", "").strip()


def parse_card(
    config: ShopConfig,
    card: Tag,
    category_definitions: list,
) -> Optional[Product]:
    anchor = card_anchor(card)
    if anchor is None:
        return None
    name = card_name(card)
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


#: 로그인·차단 화면의 **구조적** 표식. 이 요소가 있으면 상품 목록이 아니다.
#:
#: `a[href*="/web/login"]` 은 넣지 않는다. 정상 카탈로그의 헤더·푸터에도
#: `My Account` 로그인 링크가 있다(신선미가 실제로 그렇다). 링크 하나로
#: 전체 수집이 막히면 그날 매장 이름이 통째로 사라진다.
#: 입력란도 form 문맥에서만 본다. 상품 카드 자체가 `<form>` 이므로 그것은 뺀다.
BLOCKED_SELECTORS = (
    ("login_form", 'form[action*="/web/login"]'),
    ("login_input", 'form:not(.oe_product_cart) input[name="password"], '
                    'form:not(.oe_product_cart) input[name="login"]'),
    ("cf_challenge", '[class*="cf-challenge"], [id*="cf-challenge"], '
                     '[class*="cf-browser-verification"], [id*="challenge-form"]'),
    ("portal_login", ".o_portal_login, .oe_login"),
)

#: 오류 문구. **본문 전체에서 찾지 않는다.** 상품명에 그 단어가 들어 있을 뿐인
#: 정상 상품이 있다 — `Forbidden Black Rice`, `Captcha Puzzle Toy`.
#: 제목과 알려진 오류 컨테이너에서만 인정한다.
BLOCKED_PHRASES = ("access denied", "forbidden", "rate limit", "too many requests")

#: 문구를 인정하는 자리.
ERROR_CONTAINERS = ".o_error, .alert-danger, .error-page, #error, .o_wrap_error"


def _blocked_marker(soup: BeautifulSoup) -> Optional[str]:
    """로그인·차단 화면의 표식을 찾는다.

    **카드가 0개일 때만 보면 안 된다.** 차단 페이지에 상품 카드 한 장이 남아
    있으면 정상 목록으로 통과하고, 그 하나가 전체 이름을 대체할 수 있다.

    반대로 **본문 문자열을 통째로 훑지도 않는다.** `Forbidden Black Rice 1kg`
    같은 정상 상품이 차단으로 오인되면 그날 이름이 전부 사라진다. 구조를 먼저
    보고, 문구는 제목·오류 컨테이너로 자리를 좁힌다.
    """
    for name, selector in BLOCKED_SELECTORS:
        if soup.select_one(selector):
            return name

    places = []
    if soup.title:
        places.append(soup.title.get_text(" ", strip=True))
    places += [node.get_text(" ", strip=True) for node in soup.select(ERROR_CONTAINERS)]
    for text in places:
        lowered = text.lower()
        for phrase in BLOCKED_PHRASES:
            if phrase in lowered:
                return phrase
    return None


def _looks_like_a_catalog(html: str) -> bool:
    """상품 목록의 골격이 있는지. 표식 검사는 `_blocked_marker` 가 따로 한다."""
    lowered = html.lower()
    return "oe_product_cart" in lowered or "o_wsale_products" in lowered


def collect_localized_names(
    catalog_base_url: str,
    client: HttpClient,
    max_pages: int = 200,
) -> LocalizedFetch:
    """현지화 상품명만 읽는다. **Odoo 전용 종료 규칙을 쓴다.**

    이 매장은 마지막 페이지 뒤에 빈 페이지를 주지 않고 **마지막 페이지를 계속
    반복한다**(실측: page 52 == 53 == 60). 그래서 Shopify 의 두 규칙이 모두
    잘못 동작한다.

      "빈 배열이면 종료"      빈 배열이 영원히 오지 않아 max_pages 까지 돈다
      "같은 지문이면 이상"     Odoo 에서는 끝에 반드시 일어나는 정상 동작

    캐논 Odoo 수집기가 이미 쓰는 규칙을 그대로 따른다 — **새 상품 ID 가 없으면
    끝이다.** 같은 매장을 두 규칙으로 읽으면 언젠가 갈라진다.

    중간 페이지가 실패하면 **거기서 멈춘다.** 뒤로 계속 가면 종료 판정이
    "새 ID 가 있다" 로 흘러가면서, 놓친 구간을 모른 채 완전한 결과처럼 끝난다.
    """
    names: Dict[str, str] = {}
    failures: List[str] = []
    warnings: List[str] = []
    conflicts: Set[str] = set()
    discovered: Set[str] = set()
    page_count = 0
    stop_reason = ""

    for page in range(1, max_pages + 1):
        url = f"{catalog_base_url}/shop?page={page}"
        try:
            response = client.get(url)
        except Exception as error:  # noqa: BLE001 - 종류를 경고에 남긴다
            failures.append(f"localized_page_failed {url} {type(error).__name__}")
            stop_reason = STOP_PAGE_FAILED
            break

        content_type = (response.headers.get("content-type") or "").lower()
        if "html" not in content_type:
            failures.append(f"localized_catalog_unrecognized {url} content-type={content_type}")
            stop_reason = STOP_UNRECOGNIZED
            break

        soup = BeautifulSoup(response.text, "html.parser")
        marker = _blocked_marker(soup)
        if marker:
            failures.append(f"localized_catalog_unrecognized {url} marker={marker}")
            stop_reason = STOP_UNRECOGNIZED
            break

        cards = soup.select("form.oe_product_cart")
        if not cards:
            # 한 페이지도 못 읽었는데 카드가 없으면 목록이 아니다. 이미 정상
            # 페이지를 읽은 뒤라면 진짜 빈 페이지일 수 있지만, 그때도 로그인·
            # 차단 표식이 있으면 받아들이지 않는다.
            if page_count == 0 or not _looks_like_a_catalog(response.text):
                failures.append(f"localized_catalog_unrecognized {url}")
                stop_reason = STOP_UNRECOGNIZED
            else:
                stop_reason = END_EMPTY_PAGE
            break

        page_ids: Set[str] = set()
        for card in cards:
            product_id = card_product_id(card)
            if not product_id:
                continue
            page_ids.add(product_id)
            if product_id in conflicts:
                continue
            title = clean_name(card_name(card))
            if not title:
                continue
            existing = names.get(product_id)
            if existing is not None and existing != title:
                # 어느 쪽이 맞는지 알 수 없다. 임의로 고르면 이전에 저장된
                # 정상 이름을 덮어쓴다. 빼면 병합이 이전 이름을 지킨다.
                conflicts.add(product_id)
                names.pop(product_id, None)
                continue
            names[product_id] = title

        new_ids = page_ids - discovered
        discovered |= page_ids
        if not new_ids:
            # 마지막 페이지의 반복이다. 이상이 아니라 정상 종료다.
            stop_reason = END_NO_NEW_IDS
            break
        page_count += 1
    else:
        failures.append(f"localized_max_pages_reached {max_pages}")
        stop_reason = STOP_MAX_PAGES

    if conflicts:
        # 순회 실패가 아니라 데이터 품질 경고다. 섞으면 이름 하나가 충돌했다고
        # 최초 수집 전체가 막힌다.
        warnings.append(f"localized_title_conflict {len(conflicts)}")
    return LocalizedFetch(
        names=names, failures=failures, warnings=warnings,
        pages=page_count, stop_reason=stop_reason,
    )
