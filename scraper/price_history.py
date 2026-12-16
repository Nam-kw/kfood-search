"""상품별 가격 변화 기록을 화면용 정적 파일로 내보낸다.

매일 수집할 때 `data/history/shop-prices/` 에 쌓는 기록(첫날 기준값 + 바뀐
내용만 담은 이벤트)을 상품마다 "가격이 바뀐 날짜와 그때 가격" 목록으로 바꾼다.
상품 카드의 "가격 변화" 버튼이 이 파일을 받아 그래프를 그린다.

## 파일을 나누는 방법

5천여 개 상품을 한 파일에 넣으면 상품 하나를 보려고 수백 KB 를 받아야 한다.
상품 ID(`rid`)의 FNV-1a 32비트 해시를 `SHARD_COUNT` 로 나눈 나머지로 파일을
고른다. 브라우저(`app/lib/price-history.ts`)도 같은 계산을 하므로 두 구현은
반드시 같아야 한다. 테스트가 고정 값으로 이를 확인한다.

## 지키는 것

- 매일 다시 만들어도 내용이 같으면 파일을 건드리지 않는다(불필요한 커밋 방지).
- 현재 목록에 있는 상품만 내보낸다. 사라진 상품의 기록은 원본에만 남는다.
- 가격이 없거나 0 이하인 날은 점으로 찍지 않는다(무료 증정·가격 미표시).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

SHARD_COUNT = 32
HISTORY_VERSION = 1

Point = Tuple[str, float, Optional[float]]


def fnv1a_32(text: str) -> int:
    value = 0x811C9DC5
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 0x01000193) & 0xFFFFFFFF
    return value


def shard_of(rid: str) -> int:
    return fnv1a_32(rid) % SHARD_COUNT


def _valid_price(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    return round(float(value), 2)


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def collect_price_series(history_root: Path, wanted: Iterable[str]) -> Dict[str, List[Point]]:
    """기준값과 이벤트를 날짜 순으로 다시 재생해 상품별 가격 변화 점을 만든다.

    점은 (UAE 날짜, 가격, 정상가 또는 None) 이고, 직전 점과 가격·정상가가 같으면
    찍지 않는다. 같은 날 여러 번 바뀌면 그날 마지막 값만 남긴다.
    """
    wanted_set = set(wanted)
    state: Dict[str, Dict[str, Any]] = {}
    series: Dict[str, List[Point]] = {}

    def record(rid: str, date: str) -> None:
        if rid not in wanted_set:
            return
        current = state.get(rid)
        if current is None:
            return
        price = _valid_price(current.get("price"))
        if price is None:
            return
        compare = _valid_price(current.get("compare_at_price"))
        if compare is not None and compare <= price:
            compare = None
        points = series.setdefault(rid, [])
        if points and points[-1][0] == date:
            points.pop()
        if points and points[-1][1] == price and points[-1][2] == compare:
            return
        points.append((date, price, compare))

    for row in _read_jsonl(history_root / "baseline.jsonl"):
        if row.get("type") != "baseline":
            continue
        state[row["rid"]] = dict(row.get("state") or {})
        record(row["rid"], row["date"])

    events_root = history_root / "events"
    event_files = sorted(events_root.glob("*.jsonl")) if events_root.exists() else []
    events: List[Dict[str, Any]] = []
    for path in event_files:
        events.extend(_read_jsonl(path))
    # 파일 안 순서가 곧 기록 순서다. 날짜·관측 시각으로 안정 정렬해 월 경계에서도 맞춘다.
    events.sort(key=lambda event: (event.get("date", ""), event.get("observed_at", "")))
    for event in events:
        kind = event.get("type")
        rid = event.get("rid")
        if not rid:
            continue
        if kind == "add":
            state[rid] = dict(event.get("state") or {})
        elif kind == "update" and rid in state:
            state[rid] = {**state[rid], **(event.get("changes") or {})}
        elif kind == "remove":
            state.pop(rid, None)
            continue
        else:
            continue
        record(rid, event["date"])
    return series


def _encode_point(point: Point) -> List[Any]:
    date, price, compare = point
    return [date, price] if compare is None else [date, price, compare]


def build_price_history(data_root: Path, public_root: Path, items: List[Dict[str, Any]]) -> Dict[str, int]:
    """`public_root/price-history/NN.json` 32개를 쓴다. 반환값은 통계."""
    history_root = data_root / "history" / "shop-prices"
    rids = [item["rid"] for item in items]
    series = collect_price_series(history_root, rids)

    shards: List[Dict[str, List[List[Any]]]] = [{} for _ in range(SHARD_COUNT)]
    for rid in sorted(series):
        shards[shard_of(rid)][rid] = [_encode_point(point) for point in series[rid]]

    out_root = public_root / "price-history"
    out_root.mkdir(parents=True, exist_ok=True)
    expected = set()
    for index, items_by_rid in enumerate(shards):
        name = f"{index:02d}.json"
        expected.add(name)
        payload = {"v": HISTORY_VERSION, "items": items_by_rid}
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        path = out_root / name
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
    for stale in out_root.glob("*.json"):
        if stale.name not in expected:
            stale.unlink()

    changed = sum(1 for points in series.values() if len(points) > 1)
    return {"products": len(series), "with_changes": changed}
