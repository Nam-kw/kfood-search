from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo


SCHEMA_VERSION = 1
UAE_TIMEZONE = ZoneInfo("Asia/Dubai")
STATE_FIELDS = (
    "category_ids",
    "price",
    "compare_at_price",
    "availability",
    "promotion_label",
    "expiry_date",
)


def ensure_history_baseline(data_root: Path, created_at: str) -> Dict[str, Any]:
    path = data_root / "history" / "shop-prices" / "baseline.jsonl"
    if path.exists():
        rows = _read_jsonl(path)
        return {
            "created": False,
            "product_count": sum(row.get("type") == "baseline" for row in rows),
            "shop_count": len({row.get("shop") for row in rows if row.get("type") == "baseline"}),
        }

    rows: List[Dict[str, Any]] = [
        {
            "schema_version": SCHEMA_VERSION,
            "type": "baseline_meta",
            "created_at": created_at,
        }
    ]
    shops = set()
    for shop_path in sorted((data_root / "shops").glob("*.json")):
        payload = _read_json(shop_path, {})
        shop = payload.get("meta", {}).get("shop")
        if not shop:
            continue
        shops.add(shop)
        observed_at = payload.get("meta", {}).get("fetched_at") or created_at
        for product in sorted(
            payload.get("products", []), key=lambda item: _record_id(shop, item)
        ):
            rows.append(
                {
                    "schema_version": SCHEMA_VERSION,
                    "type": "baseline",
                    "date": _uae_date(observed_at),
                    "observed_at": observed_at,
                    "shop": shop,
                    "rid": _record_id(shop, product),
                    "state": _product_state(product),
                }
            )
    _write_jsonl(path, rows)
    return {"created": True, "product_count": len(rows) - 1, "shop_count": len(shops)}


def build_shop_events(
    shop: str,
    previous: Optional[Dict[str, Any]],
    current: Optional[Dict[str, Any]],
    observed_at: str,
    status: str,
) -> List[Dict[str, Any]]:
    if status not in {"success", "failure"}:
        raise ValueError(f"unsupported observation status: {status}")
    date = _uae_date(observed_at)
    events: List[Dict[str, Any]] = [
        _with_event_id(
            {
                "schema_version": SCHEMA_VERSION,
                "type": "shop_observation",
                "date": date,
                "observed_at": observed_at,
                "shop": shop,
                "status": status,
            },
            identity={"type": "shop_observation", "date": date, "shop": shop, "status": status},
        )
    ]
    if status == "failure":
        return events

    previous_by_id = _products_by_id(shop, previous)
    current_by_id = _products_by_id(shop, current)
    for rid in sorted(set(previous_by_id) | set(current_by_id)):
        if rid not in previous_by_id:
            event = {
                "schema_version": SCHEMA_VERSION,
                "type": "add",
                "date": date,
                "observed_at": observed_at,
                "shop": shop,
                "rid": rid,
                "state": _product_state(current_by_id[rid]),
            }
            events.append(_with_event_id(event))
            continue
        if rid not in current_by_id:
            event = {
                "schema_version": SCHEMA_VERSION,
                "type": "remove",
                "date": date,
                "observed_at": observed_at,
                "shop": shop,
                "rid": rid,
            }
            events.append(_with_event_id(event))
            continue

        old_state = _product_state(previous_by_id[rid])
        new_state = _product_state(current_by_id[rid])
        changes = {
            field: new_state[field]
            for field in STATE_FIELDS
            if old_state[field] != new_state[field]
        }
        if changes:
            event = {
                "schema_version": SCHEMA_VERSION,
                "type": "update",
                "date": date,
                "observed_at": observed_at,
                "shop": shop,
                "rid": rid,
                "changes": changes,
            }
            events.append(_with_event_id(event))
    return events


def append_history_events(data_root: Path, events: Iterable[Dict[str, Any]]) -> int:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for event in events:
        month = str(event["date"])[:7]
        grouped.setdefault(month, []).append(event)

    appended = 0
    for month, month_events in grouped.items():
        path = data_root / "history" / "shop-prices" / "events" / f"{month}.jsonl"
        existing = _read_jsonl(path) if path.exists() else []
        seen = {row.get("event_id") for row in existing}
        new_rows = [event for event in month_events if event.get("event_id") not in seen]
        if not new_rows:
            continue
        _write_jsonl(path, [*existing, *new_rows])
        appended += len(new_rows)
    return appended


def reconstruct_history_state(
    data_root: Path, through_date: Optional[str] = None
) -> Dict[str, Dict[str, Any]]:
    baseline_path = data_root / "history" / "shop-prices" / "baseline.jsonl"
    state: Dict[str, Dict[str, Any]] = {}
    for row in _read_jsonl(baseline_path):
        if row.get("type") == "baseline" and (
            through_date is None or row.get("date", "") <= through_date
        ):
            state[row["rid"]] = row["state"]

    events_root = data_root / "history" / "shop-prices" / "events"
    for path in sorted(events_root.glob("*.jsonl")) if events_root.exists() else []:
        for event in _read_jsonl(path):
            if through_date is not None and event.get("date", "") > through_date:
                continue
            event_type = event.get("type")
            if event_type == "add":
                state[event["rid"]] = event["state"]
            elif event_type == "update" and event["rid"] in state:
                state[event["rid"]] = {**state[event["rid"]], **event["changes"]}
            elif event_type == "remove":
                state.pop(event["rid"], None)
    return state


def _products_by_id(shop: str, payload: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    if not payload:
        return {}
    return {_record_id(shop, product): product for product in payload.get("products", [])}


def _record_id(shop: str, product: Dict[str, Any]) -> str:
    variant = product.get("source_variant_id") or "_"
    return f"{shop}:{product.get('source_product_id')}:{variant}"


def _product_state(product: Dict[str, Any]) -> Dict[str, Any]:
    state = {field: product.get(field) for field in STATE_FIELDS}
    state["category_ids"] = sorted(set(state["category_ids"] or []))
    return state


def _uae_date(observed_at: str) -> str:
    parsed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    return parsed.astimezone(UAE_TIMEZONE).date().isoformat()


def _with_event_id(
    event: Dict[str, Any], identity: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    if identity is None:
        # State transitions keep their observation time so A -> B -> A -> B
        # within one UAE day remains a replayable sequence. Daily observation
        # events pass an explicit identity that intentionally collapses repeat
        # success or failure heartbeats.
        identity = event
    canonical = json.dumps(
        identity,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {**event, "event_id": hashlib.sha256(canonical).hexdigest()[:20]}


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        for row in rows:
            json.dump(row, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
    temp.replace(path)
