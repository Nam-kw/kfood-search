from bs4 import BeautifulSoup

from scraper.adapters.odoo import parse_card
from scraper.shops import SHOPS


def test_odoo_card_uses_template_id_and_url_gtin() -> None:
    card = BeautifulSoup(
        """
        <form class="oe_product_cart" aria-label="CJ Fish Cake (Square) 1kg">
          <div class="oe_product_image"><img data-src="/web/image/product.image/99/image_512/fish-cake.webp?unique=abc" /></div>
          <h2 class="o_wsale_products_item_title">
            <a href="/shop/8801242651188-cj-fish-cake-square-1kg-18013"><span>CJ Fish Cake (Square) 1kg</span></a>
          </h2>
          <div class="product_price"><span class="oe_currency_value">38.00</span> AED</div>
          <input name="product_template_id" value="18013" />
          <button class="a-submit">Add to Cart</button>
        </form>
        """,
        "html.parser",
    ).select_one("form")
    product = parse_card(SHOPS["shinsunmi"], card, [])
    assert product is not None
    assert product.source_product_id == "18013"
    assert product.price == 38.0
    assert product.availability == "in_stock"
    assert product.gtin_candidate == "8801242651188"
    assert product.source_image_url == "https://shinsunmi.ae/web/image/product.image/99/image_512/fish-cake.webp?unique=abc"


def test_odoo_first_page_contract_starts_at_one() -> None:
    from scraper.adapters.odoo import collect

    class Response:
        def __init__(self, text):
            self.text = text

    class Client:
        def __init__(self):
            self.urls = []

        def get(self, url):
            self.urls.append(url)
            product_id = "101" if "page=1" in url else "102"
            return Response(
                f'''<form class="oe_product_cart">
                  <h2 class="o_wsale_products_item_title"><a href="/shop/item-{product_id}">Item {product_id}</a></h2>
                  <div class="product_price"><span class="oe_currency_value">10.00</span></div>
                  <input name="product_template_id" value="{product_id}" />
                </form>'''
            )

    client = Client()
    result = collect(SHOPS["shinsunmi"], client, [], max_pages=2)
    assert client.urls == ["https://shinsunmi.ae/shop?page=1", "https://shinsunmi.ae/shop?page=2"]
    assert result.discovered_count == 2


class Response:
    def __init__(self, text: str) -> None:
        self.text = text


def _card(product_id: str, name: str = None) -> str:
    name = name or f"Item {product_id}"
    return f'''<form class="oe_product_cart">
      <h2 class="o_wsale_products_item_title"><a href="/shop/item-{product_id}">{name}</a></h2>
      <div class="product_price"><span class="oe_currency_value">10.00</span></div>
      <input name="product_template_id" value="{product_id}" />
      <button class="a-submit">Add to Cart</button>
    </form>'''


def _nav(*links) -> str:
    return "".join(f'<a href="{href}">{label}</a>' for href, label in links)


class CategoryClient:
    """`/shop` 전량 목록과 카테고리 페이지를 함께 흉내낸다.

    이 매장은 `/shop` 목록에 카테고리를 싣지 않아서 예전에는
    source_categories 가 989개 전부 비어 있었다.
    """

    def __init__(self, shop_pages, category_pages, nav="") -> None:
        self.shop_pages = shop_pages          # {page: [product_id]}
        self.category_pages = category_pages  # {path: {page: [product_id]}}
        self.nav = nav
        self.urls = []

    def get(self, url: str) -> Response:
        self.urls.append(url)
        path = url.replace("https://shinsunmi.ae", "")
        if path.startswith("/shop?page="):
            page = int(path.split("=")[1])
            body = "".join(_card(pid) for pid in self.shop_pages.get(page, []))
            return Response(self.nav + body if page == 1 else body)
        base, _, tail = path.partition("/page/")
        page = int(tail) if tail else 1
        body = "".join(_card(pid) for pid in self.category_pages.get(base, {}).get(page, []))
        return Response(body)


def _collect(client, max_pages: int = 5):
    from scraper.adapters.odoo import collect

    return collect(SHOPS["shinsunmi"], client, [], max_pages=max_pages)


def test_products_without_any_category_are_kept() -> None:
    """카테고리에 없는 상품이 사라지면 안 된다.

    `/shop` 전량 수집이 진실의 원천이고 카테고리는 신호를 덧붙일 뿐이다.
    """
    client = CategoryClient(
        shop_pages={1: ["101", "102"]},
        category_pages={"/shop/category/snacks-413": {1: ["101"]}},
        nav=_nav(("/shop/category/snacks-413", "Snacks & Sweets")),
    )
    products = {p.source_product_id: p for p in _collect(client).products}

    assert set(products) == {"101", "102"}
    assert products["101"].source_categories == ["Snacks & Sweets"]
    assert products["102"].source_categories == [], "카테고리가 없어도 남아야 한다"


def test_multiple_source_categories_are_merged_without_duplicating_products() -> None:
    client = CategoryClient(
        shop_pages={1: ["101"]},
        category_pages={
            "/shop/category/snacks-413": {1: ["101"]},
            "/shop/category/frozen-17": {1: ["101"]},
        },
        nav=_nav(
            ("/shop/category/snacks-413", "Snacks & Sweets"),
            ("/shop/category/frozen-17", "Frozen Food"),
        ),
    )
    result = _collect(client)

    assert len(result.products) == 1, "같은 상품이 여러 카테고리에 있어도 하나여야 한다"
    assert result.products[0].source_categories == ["Frozen Food", "Snacks & Sweets"]


def test_category_pagination_is_followed_to_the_end() -> None:
    client = CategoryClient(
        shop_pages={1: ["101", "102", "103"]},
        category_pages={
            "/shop/category/snacks-413": {1: ["101"], 2: ["102"], 3: ["103"]},
        },
        nav=_nav(("/shop/category/snacks-413", "Snacks & Sweets")),
    )
    products = {p.source_product_id: p for p in _collect(client).products}

    assert [p.source_categories for p in products.values()] == [["Snacks & Sweets"]] * 3
    assert "https://shinsunmi.ae/shop/category/snacks-413/page/3" in client.urls


def test_repeated_last_page_stops_the_crawl() -> None:
    """마지막 페이지를 넘어가면 Odoo 가 같은 목록을 다시 준다.

    새 id 가 없으면 멈춘다. 안 그러면 max_pages 까지 같은 요청을 반복한다.
    """
    class Repeating(CategoryClient):
        def get(self, url):
            self.urls.append(url)
            path = url.replace("https://shinsunmi.ae", "")
            if path.startswith("/shop?page="):
                page = int(path.split("=")[1])
                body = "".join(_card(pid) for pid in self.shop_pages.get(page, []))
                return Response(self.nav + body if page == 1 else body)
            return Response(_card("101"))  # 어느 페이지를 물어도 같은 상품

    client = Repeating(
        shop_pages={1: ["101"]},
        category_pages={},
        nav=_nav(("/shop/category/snacks-413", "Snacks & Sweets")),
    )
    _collect(client, max_pages=20)

    category_urls = [u for u in client.urls if "/shop/category/" in u]
    assert len(category_urls) == 2, f"1페이지와 2페이지만 봐야 한다: {category_urls}"


def test_the_old_crawl_still_works_without_a_category_nav() -> None:
    client = CategoryClient(shop_pages={1: ["101", "102"]}, category_pages={}, nav="")
    result = _collect(client)

    assert len(result.products) == 2
    assert all(p.source_categories == [] for p in result.products)
    assert not [u for u in client.urls if "/shop/category/" in u]


def test_the_same_category_under_several_slugs_is_visited_once() -> None:
    """같은 카테고리가 여러 slug 로 노출된다.

    실측: 링크 39개가 끝의 id 로 묶으면 그보다 적다. 중복을 없애지 않으면
    같은 페이지를 두 번 받고 라벨도 두 개가 된다.
    """
    client = CategoryClient(
        shop_pages={1: ["101"]},
        category_pages={"/shop/category/household-daily-goods-9": {1: ["101"]}},
        nav=_nav(
            ("/shop/category/household-daily-goods-9", "Household & Daily Goods"),
            ("/shop/category/korean-household-daily-goods-dubai-9", "Household & Daily Goods"),
        ),
    )
    result = _collect(client)

    visited = {u.split("/page/")[0] for u in client.urls if "/shop/category/" in u}
    assert visited == {"https://shinsunmi.ae/shop/category/household-daily-goods-9"}
    assert result.products[0].source_categories == ["Household & Daily Goods"]


def test_store_labels_are_stored_verbatim() -> None:
    """`Non-Muslim`·`Promotion` 도 매장이 쓴 문자열 그대로 남긴다.

    이번 단계에서는 원본 신호일 뿐이다. halal_status 나 promotion 으로
    바꾸지 않는다 — 근거 없는 자동 판정을 만들지 않기 위해서다.
    """
    client = CategoryClient(
        shop_pages={1: ["101"]},
        category_pages={
            "/shop/category/non-muslim-406": {1: ["101"]},
            "/shop/category/promotion-category-402": {1: ["101"]},
        },
        nav=_nav(
            ("/shop/category/non-muslim-406", "Non-Muslim"),
            ("/shop/category/promotion-category-402", "Promotion"),
        ),
    )
    product = _collect(client).products[0]

    assert product.source_categories == ["Non-Muslim", "Promotion"]
    assert not hasattr(product, "halal_status")
    assert product.promotion_label is None


def test_collection_is_deterministic() -> None:
    def build():
        return CategoryClient(
            shop_pages={1: ["101", "102"]},
            category_pages={
                "/shop/category/snacks-413": {1: ["102", "101"]},
                "/shop/category/frozen-17": {1: ["101"]},
            },
            nav=_nav(
                ("/shop/category/snacks-413", "Snacks & Sweets"),
                ("/shop/category/frozen-17", "Frozen Food"),
            ),
        )

    first = {p.source_product_id: p.source_categories for p in _collect(build()).products}
    second = {p.source_product_id: p.source_categories for p in _collect(build()).products}
    assert first == second
    assert first["101"] == ["Frozen Food", "Snacks & Sweets"]


def test_a_product_only_in_a_category_page_does_not_change_the_count() -> None:
    """카테고리 페이지에만 있는 상품은 추가하지 않는다.

    `/shop` 전량 수집이 상품 목록의 진실이다. 여기서 상품을 만들면 상품 수가
    말없이 늘고, 그 상품에는 가격·재고·이미지가 없다. 세기만 하고 경고로 남긴다.
    """
    client = CategoryClient(
        shop_pages={1: ["101"]},
        category_pages={"/shop/category/snacks-413": {1: ["101", "999"]}},
        nav=_nav(("/shop/category/snacks-413", "Snacks & Sweets")),
    )
    result = _collect(client)

    assert [p.source_product_id for p in result.products] == ["101"]
    assert any("category_only_count=1" in w for w in result.warnings), result.warnings
    assert any("ids=999" in w for w in result.warnings), "어떤 상품인지 남겨야 확인할 수 있다"


def test_a_dead_category_link_does_not_fail_the_whole_shop() -> None:
    """죽은 카테고리 링크 하나가 매장 전체 수집을 죽이면 안 된다.

    실측에서 내비의 `fruits-vegetables-21` 이 404 였고, 그 한 건이 989개
    수집을 통째로 실패시켰다. `/shop` 전량 수집은 이미 끝난 뒤였다.
    신호를 덧붙이는 작업은 본 수집의 성패를 바꾸지 않는다.
    """
    class Broken(CategoryClient):
        def get(self, url):
            if "fruits-vegetables-21" in url:
                self.urls.append(url)
                raise RuntimeError("404 Client Error: NOT FOUND")
            return super().get(url)

    client = Broken(
        shop_pages={1: ["101", "102"]},
        category_pages={"/shop/category/snacks-413": {1: ["101"]}},
        nav=_nav(
            ("/shop/category/fruits-vegetables-21", "Fruits & Vegetables"),
            ("/shop/category/snacks-413", "Snacks & Sweets"),
        ),
    )
    result = _collect(client)

    assert len(result.products) == 2, "상품은 그대로 수집돼야 한다"
    products = {p.source_product_id: p for p in result.products}
    assert products["101"].source_categories == ["Snacks & Sweets"], "다른 카테고리는 계속 붙는다"
    assert any("category pages failed" in w for w in result.warnings), result.warnings


def test_source_categories_do_not_change_the_live_category_ids() -> None:
    """이번 단계는 **원본 신호 수집만**이다.

    여기서 재분류하면 다음 cron 이 도는 순간 라이브 카테고리가 말없이 바뀐다.
    새 신호로 분류를 바꾸는 것은 분류기를 따로 만들어 dry-run 으로 검증한 뒤에
    할 일이다. 지금은 이름 기반 category_ids 를 그대로 둔다.
    """
    import json
    from pathlib import Path

    # 실제 정의를 쓴다. 손으로 만든 픽스처는 형식이 어긋나 계약을 못 지킨다.
    definitions = json.loads(
        (Path(__file__).resolve().parents[1] / "config/categories.json").read_text(encoding="utf-8")
    )

    def run(nav, category_pages):
        from scraper.adapters.odoo import collect

        client = CategoryClient(
            shop_pages={1: ["101"]}, category_pages=category_pages, nav=nav
        )
        client.shop_pages = {1: ["101"]}
        return collect(SHOPS["shinsunmi"], client, definitions, max_pages=5).products[0]

    without = run("", {})
    with_signal = run(
        _nav(("/shop/category/frozen-17", "Frozen Food")),
        {"/shop/category/frozen-17": {1: ["101"]}},
    )

    assert with_signal.source_categories == ["Frozen Food"], "신호는 저장돼야 한다"
    assert with_signal.category_ids == without.category_ids, (
        f"원본 신호가 라이브 카테고리를 바꾸면 안 된다: "
        f"{without.category_ids} → {with_signal.category_ids}"
    )


def test_the_signal_coverage_is_logged() -> None:
    """실패한 카테고리와 최종 보유율을 남긴다. 조용히 줄어들면 알 수 없다."""
    client = CategoryClient(
        shop_pages={1: ["101", "102"]},
        category_pages={"/shop/category/snacks-413": {1: ["101"]}},
        nav=_nav(("/shop/category/snacks-413", "Snacks & Sweets")),
    )
    result = _collect(client)

    assert any("source_categories 1/2" in w for w in result.warnings), result.warnings
    assert any("from 1 categories" in w for w in result.warnings), result.warnings
