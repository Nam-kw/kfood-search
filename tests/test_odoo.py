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
