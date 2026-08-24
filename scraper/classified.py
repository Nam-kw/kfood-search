"""새 분류 결과를 저장한다(shadow). 기존 `category_ids` 를 덮지 않는다.

베타 적용 전까지 화면에 나가지 않는다. 인덱서가 스위치로 읽는다.
런타임에 필요한 최소 필드만 담는다 — evidence 를 넣으면 269KB 가 3.8MB 가 된다.
그 상세는 진단 도구(`scripts/category_dry_run.py --report`)가 out/ 에 낸다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

from . import atomic_json
from .categorize import Rules, classify

SCHEMA_VERSION = 1
# 분류 규칙이 바뀌면 올린다. 신고를 어느 판이 낸 결과인지 되짚는 근거다.
CLASSIFIER_VERSION = "1.5"

# 화면에 적용할 신뢰도. low·review 는 other 로 간다.
APPLIED_CONFIDENCE = ("high", "medium")


def build(shops: Dict[str, Iterable[Dict[str, Any]]], rules: Rules,
          generated_at: str) -> Dict[str, Any]:
    """상품 데이터에서 분류 결과를 만든다. 네트워크를 쓰지 않는다.

    키는 문자열을 합치지 않고 shop → source_product_id 로 중첩한다. 상품 ID 에
    구분자가 섞여도 깨지지 않고, dkj/shinsunmi 의 ID 충돌 206건도 갈린다.
    """
    results: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for shop in sorted(shops):
        bucket: Dict[str, Dict[str, Any]] = {}
        for product in shops[shop]:
            outcome = classify(product, shop, rules)
            entry: Dict[str, Any] = {"c": outcome.primary_category, "cf": outcome.confidence}
            # 매장 명시 또는 상품명에 돼지고기가 명확한 경우만 공개 필터로 보낸다.
            # bacon·ham처럼 대체품이 있는 `review`와 아무 표시가 없는 `unknown`은
            # 할랄/논할랄 어느 쪽으로도 단정하지 않는다.
            if outcome.halal_status == "non_halal":
                entry["h"] = "non_halal"
            reason = outcome.category_review_reason or outcome.resolution_reason
            if reason:
                entry["r"] = reason
            previous = bucket.get(outcome.source_product_id)
            if previous:
                # 카테고리와 논할랄은 서로 다른 축이다. variant 카테고리가
                # 일치해도 논할랄 표기만 다를 수 있고, 그 차이 때문에 카테고리를
                # review 로 내리면 안 된다. 반대로 카테고리가 갈리더라도 한
                # variant 의 명시적 논할랄 표시는 잃지 않는다.
                non_halal = previous.get("h") == "non_halal" or entry.get("h") == "non_halal"
                previous_category = {key: previous.get(key) for key in ("c", "cf", "r") if key in previous}
                entry_category = {key: entry.get(key) for key in ("c", "cf", "r") if key in entry}
                if previous.get("r") == "variant_disagreement" or previous_category != entry_category:
                    entry = {"c": None, "cf": "review", "r": "variant_disagreement"}
                if non_halal:
                    entry["h"] = "non_halal"
            bucket[outcome.source_product_id] = entry
        results[shop] = dict(sorted(bucket.items()))
    return {
        "schema_version": SCHEMA_VERSION,
        "classifier_version": CLASSIFIER_VERSION,
        "generated_at": generated_at,
        "results": results,
    }


def load(path: Path) -> Tuple[Dict[str, Any], str]:
    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "classifier_version": CLASSIFIER_VERSION,
                "results": {}}, ""
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    payload.setdefault("results", {})
    return payload, atomic_json.fingerprint(path)


def save(path: Path, payload: Dict[str, Any], expected: Optional[str] = None) -> str:
    return atomic_json.save_json(path, payload, expected)


def applied_category(payload: Dict[str, Any], shop: str, source_product_id: str) -> Optional[str]:
    """화면에 쓸 카테고리. 적용 대상이 아니면 None (호출부가 other 로 보낸다)."""
    entry = payload.get("results", {}).get(shop, {}).get(str(source_product_id))
    if not entry or entry.get("cf") not in APPLIED_CONFIDENCE:
        return None
    return entry.get("c")


def stats(payload: Dict[str, Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {"total": 0, "applied": 0}
    for bucket in payload.get("results", {}).values():
        for entry in bucket.values():
            counts["total"] += 1
            counts[entry.get("cf", "?")] = counts.get(entry.get("cf", "?"), 0) + 1
            if entry.get("cf") in APPLIED_CONFIDENCE and entry.get("c"):
                counts["applied"] += 1
    return counts
