"""Odoo 이름 수집기와 최초 확보율 관문.

Odoo 는 **마지막 페이지 뒤에 빈 페이지를 주지 않고 마지막 페이지를 계속
반복한다**(실측: shinsunmi page 52 == 53 == 60). 그래서 Shopify 의 종료 규칙을
그대로 쓰면 두 가지가 함께 어긋난다.

  "빈 배열이면 종료"      빈 배열이 영원히 오지 않아 max_pages 까지 돈다
  "같은 지문이면 이상"     Odoo 에서는 끝에 반드시 일어나는 정상 동작

여기서 지키는 것은 그 차이가 코드에 남아 있는지다.
"""
from __future__ import annotations

import pytest

from scraper.adapters.odoo import collect_localized_names
from scraper.adapters.shopify import collect_localized_names as collect_shopify_names
from scraper.localized import (
    COMPLETE,
    PARTIAL,
    END_NO_NEW_IDS,
    FAILED,
    STOP_MAX_PAGES,
    STOP_PAGE_FAILED,
    STOP_UNRECOGNIZED,
    LocaleStatus,
    LocalizedFetch,
    merge_localized,
    previous_maps,
)
from scraper.models import Product

CARD = """
<form class="oe_product_cart">
  <input name="product_template_id" value="{pid}"/>
  <h2 class="o_wsale_products_item_title"><a href="/shop/p-{pid}">{name}</a></h2>
</form>
"""


def page_html(items):
    """상품 목록 페이지. items 가 비면 목록 껍데기만 남는다."""
    cards = "".join(CARD.format(pid=pid, name=name) for pid, name in items)
    return f'<html><body><div class="o_wsale_products_grid">{cards}</div></body></html>'


LOGIN_HTML = '<html><body><form action="/web/login"><input name="login"/></form></body></html>'
BLOCKED_HTML = '<html><body><div class="cf-challenge">Access denied</div></body></html>'


class FakeResponse:
    def __init__(self, text, content_type="text/html; charset=utf-8"):
        self.text = text
        self.headers = {"content-type": content_type}


class FakeClient:
    def __init__(self, pages, default=None):
        self.pages = pages
        self.default = default
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        page = int(url.split("page=")[1])
        value = self.pages.get(page, self.default)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise AssertionError(f"예상하지 못한 page={page} 요청")
        return value if isinstance(value, FakeResponse) else FakeResponse(value)


# --- Odoo 종료 규칙 -----------------------------------------------------------

def test_repeated_last_page_is_a_normal_end_not_a_failure() -> None:
    """Odoo 의 정상 종료다. Shopify 처럼 이상으로 적으면 매 실행이 partial 이 된다."""
    tail = page_html([("9", "마지막")])
    client = FakeClient({
        1: page_html([("1", "간장"), ("2", "고추장")]),
        2: page_html([("9", "마지막")]),
    }, default=tail)

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간장", "2": "고추장", "9": "마지막"}
    assert fetch.stop_reason == END_NO_NEW_IDS
    assert fetch.failures == []
    assert fetch.traversal_complete is True


def test_repeated_page_does_not_walk_to_max_pages() -> None:
    """상한까지 돌면 매장에 200배 요청을 보낸다."""
    same = page_html([("1", "간장")])
    client = FakeClient({}, default=same)

    fetch = collect_localized_names("https://x.example/ko_KR", client, max_pages=200)

    assert len(client.urls) == 2, "1페이지 + 새 ID 가 없다고 확인한 2페이지"
    assert fetch.stop_reason == END_NO_NEW_IDS


def test_max_pages_is_not_a_normal_end() -> None:
    client = FakeClient({page: page_html([(str(page), f"이름{page}")]) for page in range(1, 10)})

    fetch = collect_localized_names("https://x.example/ko_KR", client, max_pages=3)

    assert fetch.stop_reason == STOP_MAX_PAGES
    assert fetch.traversal_complete is False
    assert any("localized_max_pages_reached" in f for f in fetch.failures)


def test_repeated_products_are_not_counted_twice() -> None:
    client = FakeClient({
        1: page_html([("1", "간장")]),
        2: page_html([("1", "간장"), ("2", "고추장")]),
    }, default=page_html([("1", "간장"), ("2", "고추장")]))

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간장", "2": "고추장"}


# --- 중간 페이지 실패은 거기서 멈춘다 -------------------------------------------

def test_mid_page_failure_stops_instead_of_skipping_ahead() -> None:
    """뒤로 계속 가면 '새 ID 가 있다' 로 흘러가 놓친 구간을 모른 채 끝난다."""
    client = FakeClient({
        1: page_html([("1", "간장")]),
        2: TimeoutError("boom"),
        3: page_html([("3", "된장")]),
    })

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간장"}
    assert fetch.stop_reason == STOP_PAGE_FAILED
    assert fetch.traversal_complete is False
    assert len(client.urls) == 2, "3페이지를 요청하면 안 된다"
    assert "page=2" in fetch.failures[0] and "TimeoutError" in fetch.failures[0]


# --- 로그인·차단 HTML ---------------------------------------------------------

@pytest.mark.parametrize("html", [LOGIN_HTML, BLOCKED_HTML])
def test_login_or_blocked_html_with_http_200_is_a_failure(html) -> None:
    """HTTP 200 만으로 성공이라고 하지 않는다. 로그인도 차단도 200 이다."""
    fetch = collect_localized_names("https://x.example/ko_KR", FakeClient({1: html}))

    assert fetch.names == {}
    assert fetch.stop_reason == STOP_UNRECOGNIZED
    assert fetch.traversal_complete is False


def test_empty_first_page_is_not_treated_as_a_normal_end() -> None:
    fetch = collect_localized_names("https://x.example/ko_KR", FakeClient({1: page_html([])}))

    assert fetch.stop_reason == STOP_UNRECOGNIZED
    assert any("localized_catalog_unrecognized" in f for f in fetch.failures)


def test_empty_page_after_a_good_one_is_accepted() -> None:
    """정상 페이지를 읽은 뒤의 빈 목록은 진짜 끝일 수 있다."""
    client = FakeClient({1: page_html([("1", "간장")]), 2: page_html([])})

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간장"}
    assert fetch.traversal_complete is True


def test_non_html_response_is_rejected_before_parsing() -> None:
    """Content-Type 을 안 보면 JSON·XML 을 HTML 파서에 넣게 된다.

    본문에 상품 카드처럼 보이는 문자열이 들어 있어도 파싱하지 않고 거부해야
    한다. 카드가 0개라 어차피 걸린다는 것은 우연이다.
    """
    body = '{"html": "' + page_html([("1", "간장")]).replace('"', "'") + '"}'
    client = FakeClient({1: FakeResponse(body, "application/json")})

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {}, "HTML 이 아니면 파싱 자체를 하지 않는다"
    assert fetch.stop_reason == STOP_UNRECOGNIZED
    assert any("content-type" in f for f in fetch.failures)


# --- 이름 규칙 (Shopify 와 같은 계약) -------------------------------------------

def test_same_id_same_name_is_fine() -> None:
    client = FakeClient({
        1: page_html([("1", "간장")]),
        2: page_html([("1", "간장"), ("2", "고추장")]),
    }, default=page_html([("1", "간장"), ("2", "고추장")]))

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간장", "2": "고추장"}
    assert not any("conflict" in f for f in fetch.failures)


def test_conflicting_name_drops_the_id() -> None:
    client = FakeClient({
        1: page_html([("1", "간장")]),
        2: page_html([("1", "전혀 다른 이름"), ("2", "고추장")]),
    }, default=page_html([("1", "x"), ("2", "고추장")]))

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert "1" not in fetch.names
    assert fetch.names == {"2": "고추장"}
    assert any("localized_title_conflict" in w for w in fetch.warnings)
    assert fetch.failures == [], "충돌은 순회 실패가 아니다"
    assert fetch.traversal_complete is True


def test_names_go_through_clean_name() -> None:
    client = FakeClient({1: page_html([("1", "간\n장"), ("2", "   ")]), 2: page_html([])})

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간 장"}


def test_uses_the_same_name_rule_as_the_canonical_parser() -> None:
    """선택자를 복사해 두 벌로 두면 마크업이 바뀌는 날 한쪽만 고쳐진다."""
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "scraper/adapters/odoo.py").read_text(encoding="utf-8")
    assert source.count("h2.o_wsale_products_item_title a") == 1, (
        "선택자는 card_anchor() 한 곳에만 있어야 한다"
    )
    assert "card_name(card)" in source
    assert source.count("card_anchor(card)") >= 3, "id·이름·파서가 모두 공용 함수를 쓴다"


# --- 최초 확보율 관문 ---------------------------------------------------------

def canonical(pid):
    return Product(
        source_product_id=pid, source_variant_id=None, variant_name=None,
        name_raw=f"N{pid}", name_clean=f"N{pid}", price=1.0, compare_at_price=None,
        availability="in_stock", url=f"https://x.example/{pid}",
    )


def gate(fetch, *, products=None, previous_status=None, minimum=0.80, previous=None):
    products = products or [canonical(str(i)) for i in range(1, 101)]
    urls, names = previous_maps(previous or [])
    return merge_localized(
        products, "ko", fetch, urls, names,
        previous_status=previous_status, min_initial_coverage=minimum,
    )


def test_first_run_applies_nothing_when_coverage_is_low() -> None:
    """page 파라미터가 무시돼 첫 20개만 온 경우. 데이터는 맞지만 공개하면 안 된다."""
    fetch = LocalizedFetch(
        names={str(i): f"이름{i}" for i in range(1, 21)}, pages=1, stop_reason=END_NO_NEW_IDS)

    merged, status = gate(fetch)

    assert status.status == FAILED
    assert status.applied_products == 0
    assert all(p.localized_names is None for p in merged)
    assert "localized_initial_coverage_low" in status.last_error


def test_first_run_applies_nothing_when_the_walk_was_incomplete() -> None:
    """확보율이 99% 여도 순회가 끊겼으면 무엇을 놓쳤는지 모른다."""
    fetch = LocalizedFetch(
        names={str(i): f"이름{i}" for i in range(1, 100)},
        failures=["localized_page_failed https://x/shop?page=50 TimeoutError"],
        pages=49, stop_reason=STOP_PAGE_FAILED)

    _, status = gate(fetch)

    assert status.status == FAILED
    assert status.applied_products == 0
    assert "localized_initial_traversal_incomplete" in status.last_error


def test_first_run_passes_when_the_walk_finished_cleanly() -> None:
    """끝까지 정상적으로 돌았는데 매장이 일부 이름을 안 준 것은 정상이다."""
    fetch = LocalizedFetch(
        names={str(i): f"이름{i}" for i in range(1, 91)}, pages=5, stop_reason=END_NO_NEW_IDS)

    _, status = gate(fetch)

    assert status.status != FAILED
    assert status.applied_products == 90


def test_gate_only_applies_before_the_first_success() -> None:
    """이미 성공한 뒤에는 급감 방어와 이전 이름 보존이 지켜준다."""
    fetch = LocalizedFetch(
        names={str(i): f"이름{i}" for i in range(1, 61)}, pages=3, stop_reason=END_NO_NEW_IDS)
    previous = LocaleStatus(
        status=COMPLETE, applied_products=100, last_success_at="2026-08-01T00:00:00Z")

    _, status = gate(fetch, previous_status=previous)

    assert status.status != FAILED
    assert status.applied_products == 60


def test_gate_is_off_when_not_configured() -> None:
    """설정하지 않은 매장의 동작을 바꾸지 않는다."""
    fetch = LocalizedFetch(names={"1": "이름"}, pages=1, stop_reason=END_NO_NEW_IDS)

    _, status = gate(fetch, minimum=0.0)

    assert status.applied_products == 1


# --- 검토에서 재현된 세 결함의 회귀 ---------------------------------------------

def test_shopify_records_a_stop_reason_so_the_first_run_can_pass() -> None:
    """회귀 — Shopify 가 stop_reason 을 안 남겨 최초 관문이 항상 실패했다.

    깨끗한 저장소에서 1004 를 처음 수집하면 100% 를 받아도 `failed · applied 0`
    이 됐다. 지금은 안 드러나지만 데이터를 복구하면 다시 켤 수 없다.
    """
    from tests.test_localized_shops import FakeClient as ShopifyClient

    fetch = collect_shopify_names("https://x.example/ko", ShopifyClient({
        1: {"products": [{"id": i, "title": f"이름{i}"} for i in range(1, 101)]},
        2: {"products": []},
    }))

    assert fetch.stop_reason == "end_empty_page"
    assert fetch.traversal_complete is True

    _, status = gate(fetch)

    assert status.status == COMPLETE
    assert status.applied_products == 100


@pytest.mark.parametrize("reason,pages", [
    ("repeated_page", {page: {"products": [{"id": 1, "title": "간장"}]} for page in range(1, 5)}),
])
def test_shopify_marks_abnormal_stops_too(reason, pages) -> None:
    from tests.test_localized_shops import FakeClient as ShopifyClient

    fetch = collect_shopify_names("https://x.example/ko", ShopifyClient(pages))

    assert fetch.stop_reason == reason
    assert fetch.traversal_complete is False


def test_shopify_max_pages_is_recorded() -> None:
    from tests.test_localized_shops import FakeClient as ShopifyClient

    fetch = collect_shopify_names("https://x.example/ko", ShopifyClient({
        page: {"products": [{"id": page, "title": f"이름{page}"}]} for page in range(1, 10)
    }), max_pages=3)

    assert fetch.stop_reason == STOP_MAX_PAGES
    assert fetch.traversal_complete is False


def test_blocked_markers_are_checked_even_when_cards_exist() -> None:
    """회귀 — 카드가 0개일 때만 봐서, 차단 페이지에 상품 한 장이 남아 있으면
    정상 목록으로 통과했다. 그 하나가 전체 이름을 대체할 수 있다.
    """
    poisoned = page_html([("1", "간장")]).replace(
        "</body>", '<div class="cf-challenge">Access denied</div></body>')

    fetch = collect_localized_names("https://x.example/ko_KR", FakeClient({1: poisoned}))

    assert fetch.names == {}, "차단 페이지의 카드를 받아들이면 안 된다"
    assert fetch.stop_reason == STOP_UNRECOGNIZED
    assert fetch.traversal_complete is False
    assert any("marker=" in f for f in fetch.failures)


def test_a_title_conflict_does_not_block_the_whole_first_run() -> None:
    """회귀 — 이름 하나가 충돌했다고 최초 수집 전체가 0건이 됐다.

    80% 관문은 일부 이름 누락을 허용하려는 설계다. 순회 실패와 데이터 품질
    경고를 섞으면 그 설계와 모순된다.
    """
    from tests.test_localized_shops import FakeClient as ShopifyClient

    # 캐논 100개를 모두 받고 그중 1개만 충돌한다. 99개가 남아야 한다.
    fetch = collect_shopify_names("https://x.example/ko", ShopifyClient({
        1: {"products": [{"id": i, "title": f"이름{i}"} for i in range(1, 101)]},
        2: {"products": [{"id": 1, "title": "다른 이름"}, {"id": 200, "title": "추가"}]},
        3: {"products": []},
    }))

    assert fetch.traversal_complete is True, "끝까지 읽었다"
    assert fetch.failures == []
    assert any("localized_title_conflict" in w for w in fetch.warnings)
    assert len(fetch.names) == 100, "캐논 100개 중 1개가 빠지고 캐논 밖 1개가 들어온다"

    _, status = gate(fetch)

    assert status.status == PARTIAL, "완전하지는 않지만 실패도 아니다"
    assert status.applied_products == 99, "충돌한 1개만 빠진다"
    assert status.localized_only_products == 1, "id 200 은 캐논에 없다"
    # 경고가 상태에 남지 않으면 운영자가 무엇이 이상했는지 알 수 없다.
    assert "localized_title_conflict" in (status.last_error or ""), (
        "품질 경고를 status 에 싣지 않으면 조용히 묻힌다"
    )


def test_traversal_failure_still_blocks_even_with_high_coverage() -> None:
    """반례 — 위 수정이 순회 실패까지 통과시키면 안 된다."""
    fetch = LocalizedFetch(
        names={str(i): f"이름{i}" for i in range(1, 100)},
        failures=["localized_page_failed https://x/shop?page=50 TimeoutError"],
        warnings=["localized_title_conflict 1"],
        pages=49, stop_reason=STOP_PAGE_FAILED)

    _, status = gate(fetch)

    assert status.status == FAILED
    assert status.applied_products == 0


def test_product_names_containing_error_words_are_not_treated_as_blocks() -> None:
    """회귀 — 본문 전체에서 문구를 찾아 정상 상품이 차단으로 오인됐다.

    그날 매장 이름이 전부 사라진다. 구조를 먼저 보고, 문구는 제목·오류
    컨테이너로 자리를 좁힌다.
    """
    innocent = ["Forbidden Black Rice 1kg", "Rate Limit Coffee",
                "Captcha Puzzle Toy", "Access Denied Hot Sauce"]
    client = FakeClient({
        1: page_html([(str(i), name) for i, name in enumerate(innocent, start=1)]),
        2: page_html([]),
    })

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert len(fetch.names) == len(innocent)
    assert fetch.traversal_complete is True
    assert fetch.failures == []


@pytest.mark.parametrize("tag,extra,in_head", [
    ("cf_challenge", '<div class="cf-challenge">확인 중</div>', False),
    ("login_form", '<form action="/web/login"><input name="login"/></form>', False),
    ("error_container", '<div class="alert-danger">Access denied</div>', False),
    ("title", "<title>403 Forbidden</title>", True),
])
def test_real_blocks_are_still_caught_even_with_cards(tag, extra, in_head) -> None:
    """반례 — 오탐을 없앤다고 진짜 차단까지 통과시키면 안 된다."""
    html = page_html([("1", "간장")])
    html = (html.replace("<html>", f"<html><head>{extra}</head>") if in_head
            else html.replace("</body>", extra + "</body>"))

    fetch = collect_localized_names("https://x.example/ko_KR", FakeClient({1: html}))

    assert fetch.names == {}, f"{tag} 를 통과시키면 안 된다"
    assert fetch.stop_reason == STOP_UNRECOGNIZED
    assert fetch.traversal_complete is False


@pytest.mark.parametrize("tag,extra", [
    ("simple_link", '<a href="/web/login">직원 로그인</a>'),
    ("my_account", '<a href="/web/login">My Account</a>'),
    ("header_and_footer", '<a href="/web/login">Sign in</a><a href="/web/login">My Account</a>'),
])
def test_a_plain_login_link_is_not_a_block(tag, extra) -> None:
    """회귀 — 정상 카탈로그의 헤더·푸터에도 로그인 링크가 있다.

    신선미가 실제로 `My Account` 를 노출한다. 링크 하나로 전체 수집이 막히면
    그날 매장 이름이 통째로 사라진다.
    """
    html = page_html([("1", "간장")]).replace("</body>", extra + "</body>")
    client = FakeClient({1: html, 2: page_html([])})

    fetch = collect_localized_names("https://x.example/ko_KR", client)

    assert fetch.names == {"1": "간장"}, f"{tag} 로 막히면 안 된다"
    assert fetch.traversal_complete is True
    assert fetch.failures == []


@pytest.mark.parametrize("tag,extra", [
    ("login_form_with_action",
     '<form action="/web/login"><input name="login"/><input name="password"/></form>'),
    ("login_form_without_action",
     '<form><input name="login"/><input name="password"/></form>'),
])
def test_a_real_login_form_is_still_a_block(tag, extra) -> None:
    """반례 — 링크를 뺀다고 진짜 로그인 화면까지 통과시키면 안 된다."""
    html = page_html([("1", "간장")]).replace("</body>", extra + "</body>")

    fetch = collect_localized_names("https://x.example/ko_KR", FakeClient({1: html}))

    assert fetch.names == {}, f"{tag} 를 통과시키면 안 된다"
    assert fetch.stop_reason == STOP_UNRECOGNIZED


def test_the_product_card_form_itself_is_never_a_login_form() -> None:
    """상품 카드가 `<form>` 이다. form 문맥만 보면 카드 자체가 걸릴 수 있다."""
    fetch = collect_localized_names(
        "https://x.example/ko_KR",
        FakeClient({1: page_html([("1", "간장"), ("2", "고추장")]), 2: page_html([])}),
    )

    assert len(fetch.names) == 2
    assert fetch.traversal_complete is True


def test_a_bare_login_input_outside_a_form_is_not_a_block() -> None:
    """form 문맥을 안 보면 떠도는 입력란 하나로 전체 수집이 막힌다.

    검색창이나 뉴스레터 구독란이 `login` 이라는 이름을 쓸 수 있고, 그것은
    로그인 화면이라는 뜻이 아니다.
    """
    stray = '<div><input name="login" placeholder="이메일 구독"/></div>'
    html = page_html([("1", "간장")]).replace("</body>", stray + "</body>")

    fetch = collect_localized_names("https://x.example/ko_KR", FakeClient({1: html, 2: page_html([])}))

    assert fetch.names == {"1": "간장"}, "form 밖의 입력란으로 막으면 안 된다"
    assert fetch.traversal_complete is True
