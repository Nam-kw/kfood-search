from __future__ import annotations

import gzip
import json
import os
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List


DEFAULT_GZIP_BUDGET_BYTES = 1_500_000

# 상품 사진은 R2 에 있고 이 도메인으로 서비스한다. 시험용 r2.dev 는 껐다(401).
IMAGE_BASE_URL = "https://images.korea-in-uae.com"


def build_public_indexes(data_root: Path, public_root: Path) -> Dict[str, int]:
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
    items: List[Dict[str, Any]] = []

    for shop_file in sorted((data_root / "shops").glob("*.json")):
        payload = _read_json(shop_file, {})
        shop = payload.get("meta", {}).get("shop")
        if not shop or shop_meta.get(shop, {}).get("status") == "unavailable":
            continue
        for product in payload.get("products", []):
            items.append(_compact_product(shop, product, image_items))
    items.sort(key=lambda item: item["rid"])

    shops = {
        shop: _compact_shop_meta(shop, meta)
        for shop, meta in sorted(shop_meta.items())
    }
    search_payload = {"shops": shops, "aliases": aliases, "items": items}
    _write_json(public_root / "search-index.json", search_payload, compact=True)

    by_category: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in items:
        for category in item.get("c", ["other"]):
            by_category[category].append(item)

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
    # 유일한 데이터라, 여기 붙는 무게는 요청마다 CPU 로 돌아온다.
    promotions = [item for item in items if item.get("promo") or item.get("cp")]
    _write_json(
        public_root / "home.json",
        {
            "shops": shops,
            "category_definitions": [
                {"id": category["id"], "ko": category["ko"], "en": category["en"]}
                for category in categories
            ],
            "promotions": _balanced_preview(promotions, 12),
        },
        compact=True,
    )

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


def _compact_product(
    shop: str, product: Dict[str, Any], image_items: Dict[str, Any] | None = None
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
        "c": product.get("category_ids") or ["other"],
        "u": product.get("url"),
    }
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


def _balanced_preview(items: Iterable[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    queues: Dict[str, Deque[Dict[str, Any]]] = defaultdict(deque)
    for item in sorted(items, key=lambda candidate: candidate["rid"]):
        if item.get("a") == "in_stock":
            queues[item["s"]].append(item)
    result: List[Dict[str, Any]] = []
    shops = sorted(queues)
    while shops and len(result) < limit:
        next_round = []
        for shop in shops:
            if queues[shop] and len(result) < limit:
                result.append(queues[shop].popleft())
            if queues[shop]:
                next_round.append(shop)
        shops = next_round
    return result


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
