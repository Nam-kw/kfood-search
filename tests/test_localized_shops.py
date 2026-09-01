"""매장별 현지화 설정, Shopify 이름 수집, 공개 게이트.

이 파일이 지키는 것은 **수집과 공개가 다른 스위치**라는 계약이다. 설정을
추가했다는 이유로 공개되면, 문제가 생겼을 때 되돌리려고 수집까지 꺼야 한다.
"""
from __future__ import annotations

import json

import pytest

from scraper.adapters.shopify import collect_localized_names
from scraper.indexer import _compact_product
from scraper.localized import CanonicalChanged, assert_canonical_unchanged, status_from_dict
from scraper.models import Product
from scraper.shops import SHOPS, LocalizedCatalog, ShopConfig, published_locales


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class FakeClient:
    """페이지별 응답을 미리 정해두는 최소 대역. 목킹 라이브러리를 쓰지 않는다."""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        page = int(url.split("page=")[1])
        value = self.pages.get(page, {"products": []})
        if isinstance(value, Exception):
            raise value
        return FakeResponse(value)


def item(pid, title):
    return {"id": pid, "title": title}


# --- 설정 -----------------------------------------------------------------

def test_localized_config_rejects_unknown_locale() -> None:
    with pytest.raises(ValueError):
        LocalizedCatalog("xx", "https://example.com/xx")


def test_localized_config_requires_https() -> None:
    with pytest.raises(ValueError):
        LocalizedCatalog("ko", "http://example.com/ko")


def test_duplicate_locale_is_rejected() -> None:
    with pytest.raises(ValueError):
        ShopConfig("x", "X", "shopify", "https://x.example", localized_catalogs=(
            LocalizedCatalog("ko", "https://x.example/ko"),
            LocalizedCatalog("ko", "https://x.example/ko2"),
        ))


def test_publish_defaults_to_off() -> None:
    """설정을 추가했다고 공개되면 되돌릴 때 수집까지 꺼야 한다."""
    catalog = LocalizedCatalog("ko", "https://x.example/ko")
    assert catalog.publish is False
    config = ShopConfig("x", "X", "shopify", "https://x.example", localized_catalogs=(catalog,))
    assert config.published_locales() == ()


def test_publish_is_bound_to_a_collected_locale() -> None:
    """수집하지 않는 언어를 공개할 방법이 없어야 한다."""
    config = ShopConfig("x", "X", "shopify", "https://x.example", localized_catalogs=(
        LocalizedCatalog("ko", "https://x.example/ko", publish=True),
    ))
    assert config.published_locales() == ("ko",)
    assert "en" not in config.published_locales()


#: 지금 한국어를 공개하는 매장. 나머지는 매장에 언어판 자체가 없다.
LOCALIZED_SHOPS = {"1004", "shinsunmi"}


def test_only_the_intended_shops_are_switched_on() -> None:
    """다른 매장이 우연히 켜지면 안 된다. 매장별로 되돌릴 수 있어야 한다."""
    for shop_id in SHOPS:
        expected = ("ko",) if shop_id in LOCALIZED_SHOPS else ()
        assert published_locales(shop_id) == expected, shop_id


def test_every_localized_shop_has_a_collector() -> None:
    """설정만 켜고 수집기를 안 붙이면 다른 플랫폼 수집기가 사이트를 때린다."""
    from scraper.main import LOCALIZED_COLLECTORS
    for shop_id in LOCALIZED_SHOPS:
        assert SHOPS[shop_id].platform in LOCALIZED_COLLECTORS, shop_id


def test_unsupported_platform_fails_instead_of_falling_back() -> None:
    """cafe24 에 현지화 설정이 붙으면 Shopify 수집기가 엉뚱한 사이트를 읽는다.

    fallback 은 조용히 잘못된 데이터를 만든다. 구성 오류로 실패해야 한다.
    """
    from scraper.main import collect_localized

    config = ShopConfig(
        "fake", "Fake", "cafe24", "https://fake.example",
        localized_catalogs=(LocalizedCatalog("ko", "https://fake.example/ko", publish=True),),
    )

    with pytest.raises(RuntimeError, match="현지화 수집기가 없다"):
        collect_localized(config, object(), [], None, 10)


def test_each_platform_uses_its_own_collector() -> None:
    from scraper.main import LOCALIZED_COLLECTORS
    from scraper.adapters import odoo, shopify

    assert LOCALIZED_COLLECTORS["shopify"] is shopify.collect_localized_names
    assert LOCALIZED_COLLECTORS["odoo"] is odoo.collect_localized_names
    assert LOCALIZED_COLLECTORS["shopify"] is not LOCALIZED_COLLECTORS["odoo"]


def test_first_run_gate_is_set_where_it_matters() -> None:
    """최초 수집에서 일부만 받은 결과가 공개되면 안 된다."""
    for shop_id in LOCALIZED_SHOPS:
        for catalog in SHOPS[shop_id].localized_catalogs:
            assert catalog.min_initial_coverage > 0, shop_id


def test_coverage_must_be_a_ratio() -> None:
    with pytest.raises(ValueError):
        LocalizedCatalog("ko", "https://x.example/ko", min_initial_coverage=1.5)


def test_unknown_shop_publishes_nothing() -> None:
    assert published_locales("does-not-exist") == ()


def test_frozen_config_has_no_mutable_default() -> None:
    """frozen 인데 안에 바뀌는 목록을 두면 얼어 있지 않다."""
    a = ShopConfig("a", "A", "shopify", "https://a.example")
    b = ShopConfig("b", "B", "shopify", "https://b.example")
    assert isinstance(a.localized_catalogs, tuple)
    assert a.localized_catalogs is b.localized_catalogs or a.localized_catalogs == ()


# --- Shopify 이름 수집 -------------------------------------------------------

def test_collects_ids_and_titles_across_pages() -> None:
    client = FakeClient({
        1: {"products": [item(1, "간장"), item(2, "고추장")]},
        2: {"products": [item(3, "된장")]},
        3: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"1": "간장", "2": "고추장", "3": "된장"}
    assert fetch.pages == 2
    assert fetch.failures == []


def test_empty_first_page_is_not_a_crash() -> None:
    fetch = collect_localized_names("https://x.example/ko", FakeClient({1: {"products": []}}))

    assert fetch.names == {}
    assert fetch.pages == 0


def test_one_failed_page_keeps_the_others_and_is_reported() -> None:
    """3페이지가 죽어도 1·2페이지 이름은 쓸 수 있다. 다만 조용하면 안 된다."""
    client = FakeClient({
        1: {"products": [item(1, "간장")]},
        2: TimeoutError("boom"),
        3: {"products": [item(3, "된장")]},
        4: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"1": "간장", "3": "된장"}
    assert len(fetch.failures) == 1
    assert "localized_page_failed" in fetch.failures[0]
    assert "page=2" in fetch.failures[0], "어느 URL 이 죽었는지 남겨야 고칠 수 있다"
    assert "TimeoutError" in fetch.failures[0]


def test_repeated_page_stops_instead_of_looping_to_max() -> None:
    """page 파라미터를 무시하는 매장이 있다. 그대로 두면 성공처럼 끝난다."""
    same = {"products": [item(1, "간장")]}
    client = FakeClient({page: same for page in range(1, 30)})

    fetch = collect_localized_names("https://x.example/ko", client, max_pages=25)

    assert fetch.pages == 1
    assert any("localized_page_repeated" in f for f in fetch.failures)
    assert len(client.urls) < 25, "상한까지 돌면 매장에 25배 요청을 보낸다"


def test_same_id_same_title_is_not_a_conflict() -> None:
    client = FakeClient({
        1: {"products": [item(1, "간장")]},
        2: {"products": [item(1, "간장"), item(2, "고추장")]},
        3: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"1": "간장", "2": "고추장"}
    assert fetch.failures == []


def test_conflicting_title_drops_the_id_instead_of_picking_one() -> None:
    """어느 쪽이 맞는지 알 수 없다. **임의로 하나를 고르지 않는다.**

    먼저 온 것을 남기면 이전에 저장된 정상 이름을 덮어쓴다. ID 를 통째로 빼면
    병합이 이전 이름을 지킨다.
    """
    client = FakeClient({
        1: {"products": [item(1, "간장")]},
        2: {"products": [item(1, "전혀 다른 이름"), item(2, "고추장")]},
        3: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"2": "고추장"}, "충돌한 ID 는 아예 빠진다"
    assert any("localized_title_conflict" in w for w in fetch.warnings)
    assert fetch.failures == [], "충돌은 순회 실패가 아니다"
    assert fetch.traversal_complete is True


def test_conflicted_id_is_not_re_added_when_it_shows_up_again() -> None:
    """한 번 충돌한 ID 를 뒤에서 다시 받으면 마지막 페이지가 조용히 이긴다."""
    client = FakeClient({
        1: {"products": [item(1, "간장")]},
        2: {"products": [item(1, "다른 이름"), item(2, "고추장")]},
        3: {"products": [item(1, "또 다른 이름"), item(3, "된장")]},
        4: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"2": "고추장", "3": "된장"}
    assert "1" not in fetch.names


def test_conflicted_id_keeps_the_previously_stored_name() -> None:
    """수집기와 병합을 이어서 본다. 따로 보면 사이가 끊겨도 양쪽 다 통과한다."""
    from scraper.localized import merge_localized, previous_maps

    client = FakeClient({
        1: {"products": [item(1, "간장")]},
        # 2번 페이지의 상품 집합이 1번과 같으면 반복 페이지로 먼저 걸린다.
        2: {"products": [item(1, "전혀 다른 이름"), item(9, "무관한 상품")]},
        3: {"products": []},
    })
    fetch = collect_localized_names("https://x.example/ko", client)
    assert "1" not in fetch.names, "전제: 충돌로 빠져 있어야 이 테스트가 성립한다"

    product = Product(
        source_product_id="1", source_variant_id=None, variant_name=None,
        name_raw="Soy Sauce", name_clean="Soy Sauce", price=1.0, compare_at_price=None,
        availability="in_stock", url="https://x.example/1",
    )
    urls, names = previous_maps([{
        "source_product_id": "1", "url": "https://x.example/1",
        "localized_names": {"ko": "저장된 정상 이름"},
    }])

    merged, status = merge_localized([product], "ko", fetch, urls, names)

    assert merged[0].localized_names["ko"] == "저장된 정상 이름"
    assert status.retained_products == 1


def test_blank_and_dirty_titles_are_cleaned_or_dropped() -> None:
    client = FakeClient({
        1: {"products": [item(1, "  간\n장  "), item(2, "   "), item(3, None)]},
        2: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"1": "간 장"}


def test_variant_titles_are_never_collected() -> None:
    client = FakeClient({
        1: {"products": [{"id": 1, "title": "간장",
                          "variants": [{"id": 11, "title": "500g"}]}]},
        2: {"products": []},
    })

    fetch = collect_localized_names("https://x.example/ko", client)

    assert fetch.names == {"1": "간장"}
    assert not hasattr(fetch, "variant_names")


def test_max_pages_is_respected() -> None:
    client = FakeClient({page: {"products": [item(page, f"이름{page}")]} for page in range(1, 50)})

    fetch = collect_localized_names("https://x.example/ko", client, max_pages=3)

    assert fetch.pages == 3
    assert len(client.urls) == 3


# --- 캐논 불변식 --------------------------------------------------------------

def canonical(pid, name, **kwargs):
    return Product(
        source_product_id=pid, source_variant_id=None, variant_name=None,
        name_raw=name, name_clean=name, price=10.0, compare_at_price=None,
        availability="in_stock", url=f"https://x.example/{pid}", **kwargs
    )


def test_canonical_check_allows_only_localized_names() -> None:
    before = [canonical("1", "Soy Sauce")]
    after = [canonical("1", "Soy Sauce", localized_names={"ko": "간장"})]

    assert_canonical_unchanged(before, after)  # 예외가 없어야 한다


def test_canonical_check_catches_a_changed_price() -> None:
    before = [canonical("1", "Soy Sauce")]
    after = [canonical("1", "Soy Sauce")]
    object.__setattr__(after[0], "price", 99.0) if False else None
    after = [Product(**{**after[0].__dict__, "price": 99.0})]

    with pytest.raises(CanonicalChanged):
        assert_canonical_unchanged(before, after)


def test_canonical_check_catches_added_rows() -> None:
    with pytest.raises(CanonicalChanged):
        assert_canonical_unchanged([canonical("1", "A")], [canonical("1", "A"), canonical("2", "B")])


# --- 저장 상태 복원 -----------------------------------------------------------

def test_status_from_dict_survives_old_and_unknown_fields() -> None:
    """LocaleStatus(**raw) 로 믿으면 옛 schema 하나에 수집이 통째로 죽는다."""
    restored = status_from_dict({
        "status": "complete", "applied_products": 10,
        "matched_count": 99, "완전히새필드": "x", "last_success_at": "2026-08-01T00:00:00Z",
    })

    assert restored.status == "complete"
    assert restored.applied_products == 10
    assert restored.last_success_at == "2026-08-01T00:00:00Z"


def test_status_from_dict_rejects_garbage() -> None:
    assert status_from_dict(None) is None
    assert status_from_dict("complete") is None
    assert status_from_dict({"status": "weird"}) is None
    assert status_from_dict({}) is None


# --- 공개 게이트 --------------------------------------------------------------

def row(name="Soy Sauce", localized=None):
    payload = {"source_product_id": "1", "name_clean": name, "url": "u"}
    if localized is not None:
        payload["localized_names"] = localized
    return payload


def test_published_shop_emits_only_allowed_locales() -> None:
    compact = _compact_product("1004", row(localized={"ko": "간장", "en": "Soy"}), None, None, {})

    assert compact["ln"] == {"ko": "간장"}, "en 은 이 매장에서 공개 대상이 아니다"


def test_unpublished_shop_emits_nothing_even_with_stored_names() -> None:
    """즉시 복구 스위치. 저장 데이터를 지우지 않고 공개만 끈다."""
    compact = _compact_product("asaks", row(localized={"ko": "간장"}), None, None, {})

    assert "ln" not in compact


def test_off_row_is_byte_identical_to_having_no_stored_names() -> None:
    """한 행 수준. 전체 산출물은 아래 test_off_build_is_byte_identical 이 본다."""
    with_names = _compact_product("asaks", row(localized={"ko": "간장"}), None, None, {})
    without = _compact_product("asaks", row(), None, None, {})

    assert json.dumps(with_names, ensure_ascii=False) == json.dumps(without, ensure_ascii=False)


def _seed_data_root(root, *, localized):
    """공개 인덱스를 만들 수 있는 최소 데이터. 실제 매장 데이터를 쓰지 않는다."""
    (root / "shops").mkdir(parents=True)
    product = {
        "source_product_id": "1", "source_variant_id": None, "variant_name": None,
        "name_raw": "Soy Sauce", "name_clean": "Soy Sauce", "price": 10.0,
        "compare_at_price": None, "availability": "in_stock",
        "url": "https://1004gourmet.com/products/soy", "source_image_url": None,
        "source_categories": [], "category_ids": ["sauces-seasonings"],
        "expiry_date": None, "promotion_label": None, "gtin_candidate": None,
        "price_status": "valid",
    }
    if localized:
        product["localized_names"] = {"ko": "간장"}
    (root / "shops/1004.json").write_text(json.dumps({
        "schema_version": 1,
        "meta": {"shop": "1004", "name": "1004 Gourmet", "platform": "shopify",
                 "currency": "AED", "fetched_at": "2026-08-31T00:00:00Z"},
        "products": [product],
    }, ensure_ascii=False), encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({"schema_version": 1, "shops": {
        "1004": {"last_success_at": "2026-08-31T00:00:00Z", "status": "fresh"}}}), encoding="utf-8")


def test_off_build_is_byte_identical_across_every_public_file(tmp_path, monkeypatch) -> None:
    """전체 산출물로 즉시 복구를 고정한다.

    한 행만 비교하면 다른 출력 경로(카테고리·프로모션·home)에서 `ln` 이 새도
    잡지 못한다. 문서가 주장하는 것은 `public/data` **전부**의 바이트 동일이다.
    """
    from scraper import shops as shops_module
    from scraper.indexer import build_public_indexes

    original = shops_module.SHOPS["1004"]
    monkeypatch.setitem(shops_module.SHOPS, "1004", ShopConfig(
        **{**original.__dict__, "localized_catalogs": (
            LocalizedCatalog("ko", "https://1004gourmet.com/ko", publish=False),)}))

    outputs = {}
    for label, localized in (("with", True), ("without", False)):
        data_root = tmp_path / label / "data"
        public_root = tmp_path / label / "public"
        data_root.mkdir(parents=True)
        _seed_data_root(data_root, localized=localized)
        build_public_indexes(data_root, public_root)
        outputs[label] = {
            path.relative_to(public_root): path.read_bytes()
            for path in sorted(public_root.rglob("*.json"))
        }

    assert outputs["with"], "산출물이 하나도 없으면 이 테스트는 아무것도 지키지 않는다"
    assert set(outputs["with"]) == set(outputs["without"]), "파일 집합이 달라졌다"
    differing = [name for name, data in outputs["with"].items() if data != outputs["without"][name]]
    assert differing == [], f"publish=False 인데 달라진 파일: {differing}"


def test_on_build_actually_emits_the_localized_name(tmp_path) -> None:
    """반례 — 위 테스트가 '아무것도 안 나와서' 통과하는 것이 아님을 보인다."""
    from scraper.indexer import build_public_indexes

    data_root = tmp_path / "data"
    data_root.mkdir(parents=True)
    _seed_data_root(data_root, localized=True)
    public_root = tmp_path / "public"
    build_public_indexes(data_root, public_root)

    index = json.loads((public_root / "search-index.json").read_text(encoding="utf-8"))
    assert index["items"][0]["ln"] == {"ko": "간장"}


def test_name_equal_to_canonical_is_not_published() -> None:
    compact = _compact_product("1004", row(localized={"ko": "Soy Sauce"}), None, None, {})

    assert "ln" not in compact


def test_blank_name_is_not_published() -> None:
    compact = _compact_product("1004", row(localized={"ko": "   "}), None, None, {})

    assert "ln" not in compact or "ko" not in compact.get("ln", {})


def test_unknown_locale_in_stored_data_never_leaks() -> None:
    """저장 데이터가 오염돼도 공개 인덱스는 허용 목록만 내보낸다."""
    compact = _compact_product("1004", row(localized={"ko": "간장", "zz": "쓰레기"}), None, None, {})

    assert compact["ln"] == {"ko": "간장"}


def test_indexer_does_not_hardcode_a_shop_id() -> None:
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "scraper/indexer.py").read_text(encoding="utf-8")
    assert 'published_locales(shop)' in source
    assert '"1004"' not in source, "매장을 인덱서에 박으면 다음 매장마다 인덱서를 고친다"
