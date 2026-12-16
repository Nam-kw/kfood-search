import json
from pathlib import Path

from scraper.price_history import (
    SHARD_COUNT,
    build_price_history,
    collect_price_series,
    fnv1a_32,
    shard_of,
)


def _write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _state(price, compare=None, availability="in_stock"):
    return {
        "availability": availability,
        "category_ids": [],
        "compare_at_price": compare,
        "expiry_date": None,
        "price": price,
        "promotion_label": None,
    }


def _history(tmp_path: Path) -> Path:
    root = tmp_path / "data" / "history" / "shop-prices"
    _write_jsonl(root / "baseline.jsonl", [
        {"type": "baseline_meta", "created_at": "2026-08-18T05:00:00Z"},
        {"type": "baseline", "date": "2026-08-18", "rid": "a:1:_", "state": _state(10.0)},
        {"type": "baseline", "date": "2026-08-18", "rid": "b:2:_", "state": _state(5.0)},
        {"type": "baseline", "date": "2026-08-18", "rid": "gone:3:_", "state": _state(4.0)},
        {"type": "baseline", "date": "2026-08-18", "rid": "free:4:_", "state": _state(0)},
    ])
    _write_jsonl(root / "events" / "2026-09.jsonl", [
        {"type": "shop_observation", "date": "2026-09-01", "shop": "a", "status": "success"},
        # 같은 날 두 번 바뀌면 마지막 값만 남는다.
        {"type": "update", "date": "2026-09-01", "observed_at": "2026-09-01T01:00:00Z", "rid": "a:1:_", "changes": {"price": 9.0}},
        {"type": "update", "date": "2026-09-01", "observed_at": "2026-09-01T02:00:00Z", "rid": "a:1:_", "changes": {"price": 8.0, "compare_at_price": 10.0}},
        # 재고만 바뀌면 점을 찍지 않는다.
        {"type": "update", "date": "2026-09-02", "observed_at": "2026-09-02T01:00:00Z", "rid": "b:2:_", "changes": {"availability": "out_of_stock"}},
        {"type": "remove", "date": "2026-09-03", "observed_at": "2026-09-03T01:00:00Z", "rid": "gone:3:_"},
    ])
    # 월 파일이 앞서 있어도 날짜 순으로 재생한다.
    _write_jsonl(root / "events" / "2026-08.jsonl", [
        {"type": "update", "date": "2026-08-20", "observed_at": "2026-08-20T01:00:00Z", "rid": "a:1:_", "changes": {"price": 11.0}},
        {"type": "add", "date": "2026-08-25", "observed_at": "2026-08-25T01:00:00Z", "rid": "new:5:_", "state": _state(3.5, compare=3.0)},
    ])
    return tmp_path / "data"


def test_fnv1a_matches_reference_values_shared_with_browser():
    # app/lib/price-history.ts 와 같은 값이어야 브라우저가 맞는 파일을 고른다.
    assert fnv1a_32("a") == 0xE40C292C
    assert fnv1a_32("1004:8291027386434:43914116628546") == 477574481
    assert shard_of("1004:8291027386434:43914116628546") == 17
    assert shard_of("한글:1:_") == 19


def test_series_replays_baseline_and_events_in_date_order(tmp_path):
    data_root = _history(tmp_path)
    series = collect_price_series(
        data_root / "history" / "shop-prices",
        ["a:1:_", "b:2:_", "gone:3:_", "free:4:_", "new:5:_"],
    )
    assert series["a:1:_"] == [("2026-08-18", 10.0, None), ("2026-08-20", 11.0, None), ("2026-09-01", 8.0, 10.0)]
    assert series["b:2:_"] == [("2026-08-18", 5.0, None)]
    assert series["gone:3:_"] == [("2026-08-18", 4.0, None)]
    # 가격 0 은 점이 아니다.
    assert "free:4:_" not in series
    # 정상가가 판매가보다 낮으면 할인으로 보지 않는다.
    assert series["new:5:_"] == [("2026-08-25", 3.5, None)]


def test_build_writes_all_shards_only_for_current_items_and_is_stable(tmp_path):
    data_root = _history(tmp_path)
    public_root = tmp_path / "public" / "data"
    stale = public_root / "price-history" / "99.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")

    stats = build_price_history(data_root, public_root, [{"rid": "a:1:_"}, {"rid": "b:2:_"}])
    files = sorted(path.name for path in (public_root / "price-history").glob("*.json"))
    assert files == [f"{index:02d}.json" for index in range(SHARD_COUNT)]
    assert stats == {"products": 2, "with_changes": 1}

    shard = json.loads((public_root / "price-history" / f"{shard_of('a:1:_'):02d}.json").read_text())
    assert shard["v"] == 1
    assert shard["items"]["a:1:_"] == [["2026-08-18", 10.0], ["2026-08-20", 11.0], ["2026-09-01", 8.0, 10.0]]
    every = {}
    for name in files:
        every.update(json.loads((public_root / "price-history" / name).read_text())["items"])
    assert set(every) == {"a:1:_", "b:2:_"}

    before = {name: (public_root / "price-history" / name).stat().st_mtime_ns for name in files}
    build_price_history(data_root, public_root, [{"rid": "a:1:_"}, {"rid": "b:2:_"}])
    after = {name: (public_root / "price-history" / name).stat().st_mtime_ns for name in files}
    assert before == after
