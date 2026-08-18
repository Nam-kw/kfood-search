from __future__ import annotations

import json

from scraper.history import (
    append_history_events,
    build_shop_events,
    ensure_history_baseline,
    reconstruct_history_state,
)


def _product(
    product_id: str,
    price: float,
    categories=None,
    availability="in_stock",
    source_image_url=None,
):
    return {
        "source_product_id": product_id,
        "source_variant_id": None,
        "category_ids": categories or ["other"],
        "price": price,
        "compare_at_price": None,
        "availability": availability,
        "promotion_label": None,
        "expiry_date": None,
        "source_image_url": source_image_url,
    }


def _payload(*products):
    return {
        "meta": {"shop": "shop", "fetched_at": "2026-08-17T00:17:00Z"},
        "products": list(products),
    }


def test_history_records_add_update_remove_and_observation(tmp_path) -> None:
    previous = _payload(
        _product("1", 10, ["snacks", "other"]),
        _product("2", 20),
    )
    current = _payload(
        _product("1", 12, ["other", "snacks"], availability="out_of_stock"),
        _product("3", 30),
    )

    events = build_shop_events(
        "shop", previous, current, "2026-08-18T00:17:00Z", status="success"
    )

    assert [event["type"] for event in events] == [
        "shop_observation",
        "update",
        "remove",
        "add",
    ]
    update = next(event for event in events if event["type"] == "update")
    assert update["changes"] == {"price": 12, "availability": "out_of_stock"}


def test_history_baseline_plus_events_reconstructs_current_state(tmp_path) -> None:
    shops = tmp_path / "shops"
    shops.mkdir()
    baseline_payload = _payload(_product("2", 20), _product("1", 10))
    (shops / "shop.json").write_text(json.dumps(baseline_payload), encoding="utf-8")

    result = ensure_history_baseline(tmp_path, "2026-08-17T00:17:00Z")
    current = _payload(_product("1", 12), _product("3", 30))
    events = build_shop_events(
        "shop", baseline_payload, current, "2026-08-18T00:17:00Z", status="success"
    )
    append_history_events(tmp_path, events)

    state = reconstruct_history_state(tmp_path)

    assert result == {"created": True, "product_count": 2, "shop_count": 1}
    assert sorted(state) == ["shop:1:_", "shop:3:_"]
    assert state["shop:1:_"]["price"] == 12


def test_appending_same_daily_events_is_idempotent(tmp_path) -> None:
    events = build_shop_events(
        "shop",
        _payload(_product("1", 10)),
        _payload(_product("1", 12)),
        "2026-08-18T00:17:00Z",
        status="success",
    )

    assert append_history_events(tmp_path, events) == 2
    assert append_history_events(tmp_path, events) == 0


def test_failed_observation_does_not_create_product_events() -> None:
    payload = _payload(_product("1", 10))

    events = build_shop_events(
        "shop", payload, payload, "2026-08-18T00:17:00Z", status="failure"
    )

    assert len(events) == 1
    assert events[0]["type"] == "shop_observation"
    assert events[0]["status"] == "failure"


def test_image_url_changes_do_not_pollute_price_history() -> None:
    previous = _payload(_product("1", 10, source_image_url="https://img.example/old.jpg"))
    current = _payload(_product("1", 10, source_image_url="https://img.example/new.jpg"))

    events = build_shop_events(
        "shop", previous, current, "2026-08-18T00:17:00Z", status="success"
    )

    assert [event["type"] for event in events] == ["shop_observation"]


def test_multiple_same_day_state_transitions_replay_in_order(tmp_path) -> None:
    shops = tmp_path / "shops"
    shops.mkdir()
    state_a = _payload(_product("1", 10))
    state_b = _payload(_product("1", 12))
    (shops / "shop.json").write_text(json.dumps(state_a), encoding="utf-8")
    ensure_history_baseline(tmp_path, "2026-08-18T00:00:00Z")

    transitions = [
        (state_a, state_b, "2026-08-18T01:00:00Z"),
        (state_b, state_a, "2026-08-18T02:00:00Z"),
        (state_a, state_b, "2026-08-18T03:00:00Z"),
    ]
    for previous, current, observed_at in transitions:
        append_history_events(
            tmp_path,
            build_shop_events("shop", previous, current, observed_at, status="success"),
        )

    state = reconstruct_history_state(tmp_path)

    assert state["shop:1:_"]["price"] == 12
