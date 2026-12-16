from __future__ import annotations

import gzip
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

from .classified import APPLIED_CONFIDENCE
from .localized import clean_name
from .price_history import build_price_history
from .seo import build_seo_pages
from .shops import published_locales


DEFAULT_GZIP_BUDGET_BYTES = 1_500_000

# 상품 사진은 R2 에 있고 이 도메인으로 서비스한다. 시험용 r2.dev 는 껐다(401).
IMAGE_BASE_URL = "https://images.korea-in-uae.com"
NON_HALAL_CATEGORY = {"id": "non-halal", "ko": "논할랄 상품", "en": "Non-Halal Products"}


def build_public_indexes(
    data_root: Path,
    public_root: Path,
    beta_categories: bool = False,
    site_root: Path | None = None,
) -> Dict[str, int]:
    """공개 인덱스를 만든다.

    `beta_categories` 가 켜지면 카테고리를 신규 15종으로 바꾼다. 기본은 꺼짐이라
    이 인자를 넘기지 않는 호출은 지금까지와 똑같이 동작한다.
    """
    project_root = Path(__file__).resolve().parents[1]
    categories = _read_json(project_root / "config/categories.json", [])
    aliases = _read_json(project_root / "config/aliases.json", [])
    manifest = _read_json(data_root / "manifest.json", {"shops": {}})
    shop_meta = manifest.get("shops", {})

    # 사진 주소는 파일 존재가 아니라 image-manifest 가 정한다.
    # R2 에 실제로 올라가 확인된 것(`active`)만 `im` 으로 나간다. `pending` 을
    # 내보내면 아직 없는 주소를 카드가 요청해 404 가 된다.
    image_manifest = _read_json(data_root / "image-manifest.json", {"items": {}})
    image_items = image_manifest.get("items", {})

    # 베타가 꺼져 있으면 빈 값을 넘긴다. 기존 category_ids 를 그대로 쓴다.
    classified = (
        _read_json(data_root / "classified.json", {"results": {}}) if beta_categories else None
    )
    # 운영자가 승인한 개별 수정. 분류 결과보다 우선한다.
    overrides = (
        _read_json(data_root / "category-overrides.json", {"overrides": {}}).get("overrides", {})
        if beta_categories else {}
    )
    items: List[Dict[str, Any]] = []

    for shop_file in sorted((data_root / "shops").glob("*.json")):
        payload = _read_json(shop_file, {})
        shop = payload.get("meta", {}).get("shop")
        if not shop or shop_meta.get(shop, {}).get("status") == "unavailable":
            continue
        for product in payload.get("products", []):
            items.append(_compact_product(shop, product, image_items, classified, overrides))
    items.sort(key=lambda item: item["rid"])

    shops = {
        shop: _compact_shop_meta(shop, meta)
        for shop, meta in sorted(shop_meta.items())
    }
    search_payload = {"shops": shops, "aliases": aliases, "items": items}
    _write_json(public_root / "search-index.json", search_payload, compact=True)

    # 카드에 할인 딱지가 보이는 상품은 전부 같은 목록에 있어야 한다. 홈에 일부
    # 상품을 넣으면 서버 번들이 무거워지고, "전체 보기"도 그 일부만 보여주는
    # 문제가 생긴다. 별도 정적 파일로 전량 내보내고 브라우저가 필요할 때만 받는다.
    promotions = [item for item in items if _has_promotion_badge(item)]
    ordered_promotions = sorted(
        promotions,
        key=lambda item: (
            item.get("a") != "in_stock",
            item.get("p") is None,
            item.get("p") or 0,
            item["rid"],
        ),
    )
    _write_json(
        public_root / "promotions.json",
        {"shops": shops, "items": ordered_promotions},
        compact=True,
    )

    by_category: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in items:
        for category in item.get("c", ["other"]):
            by_category[category].append(item)
        # 논할랄은 주 카테고리를 대체하지 않는 교차 분류다. 예를 들어 논할랄
        # 라면은 noodles 목록에도, non-halal 목록에도 함께 들어간다.
        if item.get("h") == "non_halal":
            by_category[NON_HALAL_CATEGORY["id"]].append(item)

    category_root = public_root / "categories"
    for category, category_items in by_category.items():
        ordered = sorted(
            category_items,
            key=lambda item: (
                item.get("a") != "in_stock",
                item.get("p") is None,
                item.get("p") or 0,
                item["rid"],
            ),
        )
        _write_json(category_root / f"{category}.json", {"shops": shops, "items": ordered}, compact=True)

    # 카테고리 미리보기(카테고리당 8개)는 만들지 않는다.
    #
    # home.json 38 KB 중 32.3 KB 가 이것이었는데 화면에서 쓰는 곳이 없다.
    # 홈은 category_definitions 로 이름만 그리고, 상품은 카테고리 페이지가
    # /data/categories/{c}.json 을 받아 그린다.
    #
    # home.json 은 홈·카테고리·구매목록 세 경로가 서버 번들에 정적 import 하는
    # 유일한 데이터라, 여기에는 상품을 넣지 않는다. 할인 상품은
    # /data/promotions.json 을 방문한 브라우저만 받는다.
    # 베타면 카테고리 이름도 신규 15종이어야 한다. 이름 목록과 상품의 카테고리가
    # 어긋나면 화면에 이름 없는 ID 가 뜬다.
    definitions = _read_json(project_root / "config/category_rules.json", {}).get(
        "categories", []) if beta_categories else categories
    if beta_categories:
        definitions = [*definitions, NON_HALAL_CATEGORY]
    home: Dict[str, Any] = {
        "shops": shops,
        "category_definitions": [
            {"id": entry["id"], "ko": entry["ko"], "en": entry["en"]}
            for entry in definitions
        ],
    }
    if beta_categories:
        # 신고 창구는 접수 주소와 Turnstile sitekey 가 **둘 다** 있을 때만 연다.
        # 하나라도 없으면 폼이 열려도 제출이 실패한다. 그 상태로 링크를 보이면
        # 사용자 신고가 조용히 사라진다.
        api = os.environ.get("REPORT_API_URL", "")
        sitekey = os.environ.get("TURNSTILE_SITEKEY", "")
        home["beta"] = {
            "classifier_version": (classified or {}).get("classifier_version", ""),
            "report_api": api if (api and sitekey) else "",
            "turnstile_sitekey": sitekey if (api and sitekey) else "",
        }
    _write_json(public_root / "home.json", home, compact=True)

    # 상품별 가격 변화 그래프용 정적 파일. 수집 기록(data/history)에서 만든다.
    build_price_history(data_root, public_root, items)

    # 검색엔진·AI 용 정적 가격표. 사이트 루트(public/)를 넘긴 호출만 만든다.
    if site_root is not None:
        build_seo_pages(site_root, items, shops, definitions, ordered_promotions, by_category)

    search_bytes = (public_root / "search-index.json").read_bytes()
    compressed_size = len(gzip.compress(search_bytes, compresslevel=9))
    budget = int(os.environ.get("SEARCH_INDEX_GZIP_BUDGET", DEFAULT_GZIP_BUDGET_BYTES))
    if compressed_size > budget:
        raise RuntimeError(
            f"search-index.json gzip size {compressed_size} exceeds budget {budget} bytes"
        )
    return {"item_count": len(items), "gzip_bytes": compressed_size}


def _compact_shop_meta(shop: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": meta.get("name", shop),
        "t": meta.get("last_success_at"),
        "st": meta.get("status", "unavailable"),
        "count": meta.get("product_count", 0),
        "currency": "AED",
    }


def _beta_categories(
    classified: Dict[str, Any], overrides: Dict[str, Any], shop: str, source_product_id: Any
) -> List[str]:
    """베타 카테고리 하나. 순서는 override > high·medium > other 다.

    기존 12종과 섞지 않는다. high·medium 이 아니면 신규 분류가 있어도 쓰지 않는다.
    """
    spid = str(source_product_id)
    approved = overrides.get(shop, {}).get(spid)
    if approved and approved.get("category"):
        return [approved["category"]]
    entry = classified.get("results", {}).get(shop, {}).get(spid)
    if entry and entry.get("cf") in APPLIED_CONFIDENCE and entry.get("c"):
        return [entry["c"]]
    return ["other"]


def _compact_product(
    shop: str,
    product: Dict[str, Any],
    image_items: Dict[str, Any] | None = None,
    classified: Dict[str, Any] | None = None,
    overrides: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    variant = product.get("source_variant_id") or "_"
    compact = {
        "rid": f"{shop}:{product['source_product_id']}:{variant}",
        "s": shop,
        "n": product.get("name_clean") or product.get("name_raw"),
        "vn": product.get("variant_name"),
        "p": product.get("price"),
        "ps": product.get("price_status", "missing" if product.get("price") is None else "valid"),
        "cp": product.get("compare_at_price"),
        "a": product.get("availability", "unknown"),
        "exp": product.get("expiry_date"),
        "promo": product.get("promotion_label"),
        "c": (
            _beta_categories(classified, overrides or {}, shop, product["source_product_id"])
            if classified is not None
            else (product.get("category_ids") or ["other"])
        ),
        "u": product.get("url"),
    }
    if classified is not None:
        spid = str(product["source_product_id"])
        # 매장이 표시를 빠뜨린 상품은 분류기가 잡지 못한다. 사람이 승인한
        # override 가 이긴다. 카테고리와 같은 파일·같은 항목을 쓴다.
        approved = (overrides or {}).get(shop, {}).get(spid) or {}
        halal = approved.get("halal") or (
            classified.get("results", {}).get(shop, {}).get(spid, {}).get("h")
        )
        if halal == "non_halal":
            compact["h"] = "non_halal"
    # 공개는 수집과 별개다. 저장 데이터에 이름이 있어도 매장 설정이 켜져
    # 있지 않으면 내보내지 않는다. 이 한 줄이 즉시 복구 스위치다.
    #
    # 기준 이름과 실제로 다른 것만 싣는다. 같은 문자열을 두 번 실으면
    # 브라우저가 받는 파일만 커지고 화면은 그대로다.
    allowed = published_locales(shop)
    # 저장값을 그대로 믿지 않는다. 병합 경로는 항상 정리하지만, 손으로 고친
    # 파일이나 옛 저장본이 공백·제어문자를 화면 이름으로 내보내면 안 된다.
    localized = {}
    for locale, raw_name in (product.get("localized_names") or {}).items():
        if locale not in allowed:
            continue
        name = clean_name(raw_name)
        if name and name != compact["n"]:
            localized[locale] = name
    if localized:
        compact["ln"] = dict(sorted(localized.items()))

    if image_items:
        entry = image_items.get(compact["rid"])
        # `active` 만 내보낸다. pending·stale·disabled 는 화면에 나가지 않는다.
        if entry and entry.get("publication_status") == "active" and entry.get("object_key"):
            compact["im"] = f"{IMAGE_BASE_URL}/{entry['object_key']}"
    if not product.get("name_clean"):
        compact["nr"] = product.get("name_raw")
    return {
        key: value
        for key, value in compact.items()
        if value is not None or key in {"p", "ps"}
    }


def _has_promotion_badge(item: Dict[str, Any]) -> bool:
    """상품 카드에 할인 딱지가 보이는 조건과 할인 목록 조건을 맞춘다."""
    return bool(
        item.get("promo")
        or item.get("cp")
        or item.get("ps") == "explicit_free_promotion"
    )


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path: Path, payload: Any, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(
            payload,
            handle,
            ensure_ascii=False,
            indent=None if compact else 2,
            separators=(",", ":") if compact else None,
        )
        handle.write("\n")
    temp.replace(path)
