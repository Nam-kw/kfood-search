from __future__ import annotations

import gzip
import json
import os
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List


DEFAULT_GZIP_BUDGET_BYTES = 1_500_000


def build_public_indexes(data_root: Path, public_root: Path) -> Dict[str, int]:
    project_root = Path(__file__).resolve().parents[1]
    categories = _read_json(project_root / "config/categories.json", [])
    aliases = _read_json(project_root / "config/aliases.json", [])
    manifest = _read_json(data_root / "manifest.json", {"shops": {}})
    shop_meta = manifest.get("shops", {})
    # 미러링된 이미지가 실제로 있는 상품에만 경로를 넣는다.
    # 파일이 없는데 경로를 내보내면 카드가 깨진 이미지를 요청한다.
    #
    # public_root 는 public/data 이고 이미지는 public/images 에 있다.
    # 브라우저가 받는 경로 /images/... 와 맞추려면 public_root 의 부모를 봐야 한다.
    images_root = public_root.parent / "images"
    items: List[Dict[str, Any]] = []

    for shop_file in sorted((data_root / "shops").glob("*.json")):
        payload = _read_json(shop_file, {})
        shop = payload.get("meta", {}).get("shop")
        if not shop or shop_meta.get(shop, {}).get("status") == "unavailable":
            continue
        for product in payload.get("products", []):
            items.append(_compact_product(shop, product, images_root))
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

    home_categories = {
        category: _balanced_preview(category_items, limit=8)
        for category, category_items in by_category.items()
        if category != "other"
    }
    promotions = [item for item in items if item.get("promo") or item.get("cp")]
    _write_json(
        public_root / "home.json",
        {
            "shops": shops,
            "category_definitions": [
                {"id": category["id"], "ko": category["ko"], "en": category["en"]}
                for category in categories
            ],
            "categories": home_categories,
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
    shop: str, product: Dict[str, Any], images_root: Path | None = None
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
    if images_root is not None:
        product_id = str(product.get("source_product_id"))
        if (images_root / shop / f"{product_id}.webp").exists():
            compact["im"] = f"/images/{shop}/{product_id}.webp"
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
