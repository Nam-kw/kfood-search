"""검색엔진·AI 가 읽을 수 있는 정적 가격 페이지.

사이트 화면은 브라우저가 `/data/*.json` 을 받아 그린다. 크롤러와 AI 검색기는
대개 스크립트를 실행하지 않아 가격을 하나도 못 본다. 그래서 같은 공개 데이터로
스크립트 없이 읽히는 HTML 을 따로 만든다.

- `prices/index.html`: 카테고리 목록
- `prices/{category}.html`: 카테고리별 상품·매장·가격 표 + JSON-LD
- `prices/deals.html`: 할인·프로모션 상품
- `sitemap.xml`, `robots.txt`, `llms.txt`

모두 `public/` 아래 정적 파일이라 Worker CPU 를 쓰지 않는다. 내용은 저장 데이터만으로
정해지므로(시각도 매장 수집 시각) `--check` 로 다시 만들어도 똑같이 나온다.
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any, Dict, Iterable, List

SITE_URL = "https://korea-in-uae.com"
# JSON-LD 는 페이지가 너무 커지지 않게 앞쪽 상품만 싣는다. 표에는 전부 있다.
JSON_LD_LIMIT = 100
DEALS_ID = "deals"

# 생성된 파일 목록. CI 와 수집 작업이 같은 목록으로 커밋·비교한다.
GENERATED_PATHS = ("prices", "sitemap.xml", "robots.txt", "llms.txt")

STATIC_PAGES = ("/", "/category?promo=1", "/living-cost", "/data-guide", "/privacy")

AVAILABILITY = {
    "in_stock": ("재고 있음", "https://schema.org/InStock"),
    "out_of_stock": ("품절", "https://schema.org/OutOfStock"),
}

STYLE = (
    "body{font-family:system-ui,-apple-system,'Apple SD Gothic Neo','Noto Sans KR',sans-serif;"
    "margin:0 auto;max-width:960px;padding:20px;color:#1d2420;line-height:1.5}"
    "a{color:#1f6b45}table{width:100%;border-collapse:collapse;font-size:14px}"
    "th,td{padding:7px 6px;border-bottom:1px solid #e3e7e2;text-align:left;vertical-align:top}"
    "th{background:#f4f6f3}td.n{white-space:nowrap;text-align:right}"
    "del{color:#7a827c}.muted{color:#5d665f;font-size:13px}nav a{margin-right:12px}"
)


def build_seo_pages(
    site_root: Path,
    items: List[Dict[str, Any]],
    shops: Dict[str, Dict[str, Any]],
    definitions: List[Dict[str, Any]],
    promotions: List[Dict[str, Any]],
    by_category: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, int]:
    updated = _latest_check(shops)
    updated_date = updated[:10] if updated else ""
    prices_root = site_root / "prices"
    prices_root.mkdir(parents=True, exist_ok=True)

    known = [entry for entry in definitions if by_category.get(entry["id"])]
    written = {"index.html"}

    for entry in known:
        name = f"{entry['id']}.html"
        _write_text(
            prices_root / name,
            _category_page(entry["ko"], entry["id"], by_category[entry["id"]], shops, updated),
        )
        written.add(name)

    _write_text(
        prices_root / f"{DEALS_ID}.html",
        _category_page("할인·프로모션", DEALS_ID, promotions, shops, updated),
    )
    written.add(f"{DEALS_ID}.html")
    _write_text(prices_root / "index.html", _index_page(known, by_category, promotions, shops, updated))

    # 카테고리가 사라지면 옛 페이지도 지운다. 남겨 두면 사이트맵에 없는 낡은 가격이 남는다.
    for stale in prices_root.glob("*.html"):
        if stale.name not in written:
            stale.unlink()

    _write_text(site_root / "sitemap.xml", _sitemap(known, updated_date))
    _write_text(site_root / "robots.txt", _robots())
    _write_text(site_root / "llms.txt", _llms(known, shops, updated))
    return {"price_pages": len(written)}


def _latest_check(shops: Dict[str, Dict[str, Any]]) -> str:
    times = [meta.get("t") for meta in shops.values() if meta.get("t")]
    return max(times) if times else ""


def _display_name(item: Dict[str, Any]) -> str:
    return (item.get("ln") or {}).get("ko") or item.get("n") or ""


def _sorted(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        items,
        key=lambda item: (
            item.get("a") == "out_of_stock",
            item.get("p") is None,
            item.get("p") or 0,
            item["rid"],
        ),
    )


def _price_cell(item: Dict[str, Any]) -> str:
    if item.get("ps") == "valid" and item.get("p"):
        text = f"AED {item['p']:.2f}"
        if item.get("cp"):
            text += f" <del>AED {item['cp']:.2f}</del>"
        return text
    if item.get("ps") == "explicit_free_promotion":
        return "매장 표기 AED 0 (특가)"
    return "매장에서 확인"


def _page(title: str, description: str, path: str, body: str, json_ld: Dict[str, Any] | None) -> str:
    ld = ""
    if json_ld is not None:
        # </script> 가 상품명에 섞여도 태그가 닫히지 않게 < 를 이스케이프한다.
        payload = json.dumps(json_ld, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        ld = f'<script type="application/ld+json">{payload}</script>'
    return (
        "<!doctype html>\n"
        '<html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title>"
        f'<meta name="description" content="{escape(description)}">'
        f'<link rel="canonical" href="{SITE_URL}{path}">'
        f"<style>{STYLE}</style>{ld}</head><body>"
        '<nav><a href="/">Korea in UAE 홈</a><a href="/prices/">가격표 전체</a>'
        '<a href="/prices/deals">할인 상품</a></nav>'
        f"{body}"
        '<p class="muted">가격은 각 매장 사이트에 공개된 값을 하루 한 번 모은 것입니다. '
        "배송비·최소 주문금액·옵션은 포함하지 않았고, 주문과 결제는 각 매장에서 합니다.</p>"
        "</body></html>\n"
    )


def _category_page(
    label: str,
    category_id: str,
    items: List[Dict[str, Any]],
    shops: Dict[str, Dict[str, Any]],
    updated: str,
) -> str:
    ordered = _sorted(items)
    path = f"/prices/{category_id}"
    in_stock = sum(1 for item in ordered if item.get("a") != "out_of_stock")
    title = f"UAE 한인마트 {label} 가격 비교 | Korea in UAE"
    description = (
        f"UAE 한인마트 {len(shops)}곳의 {label} 상품 {len(ordered)}개 가격을 매장별로 비교합니다. "
        f"재고 있는 상품 {in_stock}개."
    )
    rows = []
    for item in ordered:
        shop_name = shops.get(item["s"], {}).get("name", item["s"])
        stock = AVAILABILITY.get(item.get("a", ""), ("확인 필요", ""))[0]
        rows.append(
            "<tr>"
            f'<td><a href="{escape(item["u"])}" rel="nofollow noopener">{escape(_display_name(item))}</a></td>'
            f"<td>{escape(shop_name)}</td>"
            f'<td class="n">{_price_cell(item)}</td>'
            f"<td>{stock}</td>"
            "</tr>"
        )
    other_link = (
        "" if category_id == DEALS_ID
        else f'<p><a href="/category?c={escape(category_id)}">사이트에서 사진과 함께 보기</a></p>'
    )
    body = (
        f"<h1>UAE 한인마트 {escape(label)} 가격</h1>"
        f'<p class="muted">상품 {len(ordered)}개 · 매장 수집 시각 {escape(updated)} (UTC)</p>'
        f"{other_link}"
        "<table><thead><tr><th>상품</th><th>매장</th><th>가격</th><th>재고</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )
    return _page(title, description, path, body, _item_list(label, path, ordered, shops))


def _item_list(
    label: str, path: str, ordered: List[Dict[str, Any]], shops: Dict[str, Dict[str, Any]]
) -> Dict[str, Any]:
    elements = []
    for position, item in enumerate(
        [item for item in ordered if item.get("ps") == "valid" and item.get("p")][:JSON_LD_LIMIT],
        start=1,
    ):
        offer: Dict[str, Any] = {
            "@type": "Offer",
            "price": f"{item['p']:.2f}",
            "priceCurrency": "AED",
            "url": item["u"],
            "seller": {"@type": "Organization", "name": shops.get(item["s"], {}).get("name", item["s"])},
        }
        availability = AVAILABILITY.get(item.get("a", ""), ("", ""))[1]
        if availability:
            offer["availability"] = availability
        product: Dict[str, Any] = {"@type": "Product", "name": _display_name(item), "offers": offer}
        if item.get("im"):
            product["image"] = item["im"]
        elements.append({"@type": "ListItem", "position": position, "item": product})
    return {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": f"UAE 한인마트 {label} 가격",
        "url": f"{SITE_URL}{path}",
        "numberOfItems": len(elements),
        "itemListElement": elements,
    }


def _index_page(
    known: List[Dict[str, Any]],
    by_category: Dict[str, List[Dict[str, Any]]],
    promotions: List[Dict[str, Any]],
    shops: Dict[str, Dict[str, Any]],
    updated: str,
) -> str:
    links = [
        f'<li><a href="/prices/{DEALS_ID}">할인·프로모션</a> ({len(promotions)}개)</li>',
        *(
            f'<li><a href="/prices/{escape(entry["id"])}">{escape(entry["ko"])}</a> '
            f"({len(by_category[entry['id']])}개)</li>"
            for entry in known
        ),
    ]
    shop_names = ", ".join(escape(meta.get("name", shop)) for shop, meta in sorted(shops.items()))
    body = (
        "<h1>UAE 한인마트 가격표</h1>"
        f"<p>{shop_names} 의 공개 가격을 카테고리별로 모았습니다. "
        f'매장 수집 시각 {escape(updated)} (UTC).</p><ul>{"".join(links)}</ul>'
    )
    return _page(
        "UAE 한인마트 가격표 | Korea in UAE",
        f"UAE 한인마트 {len(shops)}곳의 상품 가격을 카테고리별로 비교합니다.",
        "/prices/",
        body,
        None,
    )


def _sitemap(known: List[Dict[str, Any]], updated_date: str) -> str:
    paths = [
        *STATIC_PAGES,
        *(f"/category?c={entry['id']}" for entry in known),
        "/prices/",
        f"/prices/{DEALS_ID}",
        *(f"/prices/{entry['id']}" for entry in known),
    ]
    lastmod = f"<lastmod>{updated_date}</lastmod>" if updated_date else ""
    urls = "".join(f"<url><loc>{escape(SITE_URL + path)}</loc>{lastmod}</url>" for path in paths)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
    )


def _robots() -> str:
    # 구매 목록은 방문자 브라우저에만 있는 개인 목록이라 색인할 내용이 없다.
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /list\n"
        "Disallow: /report\n"
        f"Sitemap: {SITE_URL}/sitemap.xml\n"
    )


def _llms(known: List[Dict[str, Any]], shops: Dict[str, Dict[str, Any]], updated: str) -> str:
    shop_lines = "\n".join(f"- {meta.get('name', shop)}" for shop, meta in sorted(shops.items()))
    category_lines = "\n".join(
        f"- [{entry['ko']} ({entry['en']})]({SITE_URL}/prices/{entry['id']})" for entry in known
    )
    return (
        "# Korea in UAE\n\n"
        "> UAE(두바이·아부다비 등) 한인마트의 공개 상품 가격을 매장별로 모아 비교하는 사이트. "
        "Compares public prices of Korean grocery stores in the UAE, updated daily. Prices in AED.\n\n"
        f"Last store check: {updated} (UTC)\n\n"
        f"## Stores\n\n{shop_lines}\n\n"
        "## Price tables (plain HTML, no JavaScript needed)\n\n"
        f"- [All categories]({SITE_URL}/prices/)\n"
        f"- [Deals and promotions]({SITE_URL}/prices/{DEALS_ID})\n"
        f"{category_lines}\n\n"
        "## Notes\n\n"
        "- Prices exclude delivery fees, minimum order and options. Orders and payment happen on each store's own site.\n"
        "- Data is collected once a day; check the store page before buying.\n"
    )


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.write_text(text, encoding="utf-8")
