import json
import re
from pathlib import Path

from scraper.seo import build_seo_pages

SHOPS = {
    "1004": {"name": "1004 Gourmet", "t": "2026-12-16T11:48:53Z"},
    "dkj": {"name": "DKJ <Food>", "t": "2026-12-15T10:00:00Z"},
}
DEFS = [{"id": "noodles", "ko": "라면·면", "en": "Noodles"}, {"id": "meat", "ko": "육류", "en": "Meat"}]
ITEMS = [
    {"rid": "1004:1:11", "s": "1004", "n": "Shin Ramyun", "ln": {"ko": "신라면"}, "p": 5.0, "ps": "valid",
     "cp": 6.0, "a": "in_stock", "c": ["noodles"], "u": "https://1004gourmet.com/products/a?variant=11"},
    {"rid": "dkj:2:_", "s": "dkj", "n": "Bad </script><b>", "p": 3.5, "ps": "valid", "a": "out_of_stock",
     "c": ["noodles"], "u": "https://dkjfooduae.ae/product/x/2/?a=1&b=2"},
    {"rid": "dkj:3:_", "s": "dkj", "n": "Free gift", "p": None, "ps": "explicit_free_promotion",
     "a": "in_stock", "c": ["noodles"], "u": "https://dkjfooduae.ae/product/y/3/"},
]


def _build(root: Path) -> None:
    by_category = {"noodles": ITEMS}
    build_seo_pages(root, ITEMS, SHOPS, DEFS, [ITEMS[0]], by_category)


def test_writes_pages_sitemap_robots_and_llms(tmp_path: Path) -> None:
    _build(tmp_path)
    names = sorted(path.name for path in (tmp_path / "prices").glob("*.html"))
    # 상품이 없는 카테고리(meat)는 만들지 않는다.
    assert names == ["deals.html", "index.html", "noodles.html"]
    sitemap = (tmp_path / "sitemap.xml").read_text()
    assert "https://korea-in-uae.com/prices/noodles" in sitemap
    assert "prices/meat" not in sitemap
    assert "<lastmod>2026-12-16</lastmod>" in sitemap
    assert "Sitemap: https://korea-in-uae.com/sitemap.xml" in (tmp_path / "robots.txt").read_text()
    assert "/prices/noodles" in (tmp_path / "llms.txt").read_text()


def test_category_page_has_prices_and_safe_json_ld(tmp_path: Path) -> None:
    _build(tmp_path)
    html = (tmp_path / "prices" / "noodles.html").read_text()
    assert "신라면" in html and "AED 5.00" in html and "<del>AED 6.00</del>" in html
    assert "매장 표기 AED 0" in html
    # 상품명·매장명·주소의 HTML 문자는 이스케이프된다.
    assert "Bad &lt;/script&gt;&lt;b&gt;" in html
    assert "DKJ &lt;Food&gt;" in html
    assert "?a=1&amp;b=2" in html
    scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert len(scripts) == 1
    data = json.loads(scripts[0])
    assert data["@type"] == "ItemList"
    # 가격이 있는 상품만 Offer 로 싣는다. 품절은 뒤로 간다.
    offers = [element["item"]["offers"] for element in data["itemListElement"]]
    assert [offer["price"] for offer in offers] == ["5.00", "3.50"]
    assert offers[0]["availability"] == "https://schema.org/InStock"
    assert offers[1]["availability"] == "https://schema.org/OutOfStock"
    assert all(offer["priceCurrency"] == "AED" for offer in offers)


def test_same_input_same_output_and_stale_pages_removed(tmp_path: Path) -> None:
    _build(tmp_path)
    first = {path.name: path.read_text() for path in (tmp_path / "prices").glob("*.html")}
    (tmp_path / "prices" / "gone.html").write_text("old")
    _build(tmp_path)
    second = {path.name: path.read_text() for path in (tmp_path / "prices").glob("*.html")}
    assert first == second
