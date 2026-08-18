from dataclasses import replace
from types import SimpleNamespace

from bs4 import BeautifulSoup

from scraper.adapters.cafe24 import _extract_category_name, collect, parse_card
from scraper.shops import SHOPS


DEFINITIONS = [
    {"id": "snacks", "terms": ["cookie", "cookies", "과자"]},
    {"id": "noodles", "terms": ["라면", "ramyun"]},
]


def _card(html: str):
    return BeautifulSoup(html, "html.parser").select_one("li")


def test_onemart_card() -> None:
    card = _card(
        """
        <li id="anchorBoxId_1946">
          <div class="thumbnail"><a href="/product/x/1946"><img ec-data-src="//ecimg.cafe24img.com/web/product/medium/item.jpg" src="data:image/gif;base64,AAAA" /></a></div>
          <strong class="name"><a href="/product/x/1946/category/23/display/1/">
            <span>Weekend Sale] 상품 450gm_유통기한 2027. 04. 14 [8809901605077]</span>
          </a></strong>
          <div class="price_wp"><div class="price">AED 57.75</div></div>
          <span class="cart"><img alt="Add to cart" /></span>
        </li>
        """
    )
    product = parse_card(SHOPS["onemart"], card, "cate_no:23", DEFINITIONS)
    assert product is not None
    assert product.source_product_id == "1946"
    assert product.price == 57.75
    assert product.expiry_date == "2027-04-14"
    assert product.promotion_label == "Weekend Sale"
    assert product.availability == "in_stock"
    assert product.source_image_url == "https://ecimg.cafe24img.com/web/product/medium/item.jpg"


def test_dkj_uses_data_price_and_soldout_icon() -> None:
    card = _card(
        """
        <li id="anchorBoxId_13077" data-price="19.35">
          <p class="name"><a href="/product/x/13077/category/26/display/1/">
            <span class="title displaynone">상품명 :</span><span>[샘표] 깻잎통조림 70g</span>
          </a></p>
          <img alt="Out-of-stock" />
        </li>
        """
    )
    product = parse_card(SHOPS["dkj"], card, "cate_no:26", DEFINITIONS)
    assert product is not None
    assert product.name_raw == "[샘표] 깻잎통조림 70g"
    assert product.price == 19.35
    assert product.availability == "out_of_stock"


def test_hmart_parses_dhs() -> None:
    card = _card(
        """
        <li id="anchorBoxId_3124">
          <strong class="name"><a href="/product/x/3124/category/45/display/1/">
            <span class="title displaynone">상품명 :</span>
            <span>Couque Dasse Cookies 289g ~~1+1~~ Sale Exp Date; 2026-09-07</span>
          </a></strong>
          <ul class="spec"><li><span>26.25 DHS</span></li></ul>
        </li>
        """
    )
    product = parse_card(SHOPS["hmart"], card, "cate_no:45", DEFINITIONS)
    assert product is not None
    assert product.price == 26.25
    assert product.expiry_date == "2026-09-07"
    assert product.promotion_label == "1+1"


def test_cafe24_category_name_is_decoded_from_route_data() -> None:
    soup = BeautifulSoup(
        '<script>var x={"category_name":"\\ud2b9\\uac00"};</script>',
        "html.parser",
    )
    assert _extract_category_name(soup) == "특가"


def test_collect_reclassifies_after_merging_promotion_and_catalogue_categories() -> None:
    definitions = [
        {
            "id": "noodles",
            "terms": ["라면"],
            "sources": {"onemart": ["면류"]},
        }
    ]
    pages = {
        "cate_no=23&page=1": _category_page("★특가★"),
        "cate_no=23&page=2": "<html></html>",
        "cate_no=24&page=1": _category_page("면류"),
        "cate_no=24&page=2": "<html></html>",
    }

    class FakeClient:
        def get(self, url: str):
            body = next(value for key, value in pages.items() if key in url)
            return SimpleNamespace(text=body)

    config = replace(SHOPS["onemart"], categories=[23, 24])
    result = collect(config, FakeClient(), definitions, max_pages=2)

    assert len(result.products) == 1
    assert result.products[0].source_categories == ["★특가★", "면류"]
    assert result.products[0].category_ids == ["noodles"]


def _category_page(name: str) -> str:
    return f"""
    <html>
      <script>var x={{"category_name":"{name}"}};</script>
      <li id="anchorBoxId_1946">
        <div class="thumbnail"><a href="/product/x/1946"><img src="/web/product/medium/item.jpg" /></a></div>
        <strong class="name"><a href="/product/x/1946/category/23/display/1/">
          <span>상품 450gm</span>
        </a></strong>
        <div class="price_wp"><div class="price">AED 57.75</div></div>
      </li>
    </html>
    """
