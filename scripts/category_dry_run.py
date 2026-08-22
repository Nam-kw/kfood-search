#!/usr/bin/env python3
"""1D 카테고리 dry-run. `data/shops/*.json` 만 읽고 아무것도 쓰지 않는다.

  python scripts/category_dry_run.py                    요약
  python scripts/category_dry_run.py --report out/       상세 JSON + sample.csv
  python scripts/category_dry_run.py --score out/sample.csv   채점 집계
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import random
import sys
from pathlib import Path
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper.categorize import Result, Rules, classify_shop  # noqa: E402

SAMPLE_SEED = 20260822
MIN_PER_CATEGORY = 20
SAMPLE_COLUMNS = [
    "shop", "source_product_id", "url", "name_clean",
    "primary_category", "confidence", "evidence", "ignored",
    "verdict", "expected_category", "notes",
]


def load_results(rules: Rules, shops_dir: Path) -> List[Result]:
    results: List[Result] = []
    for path in sorted(shops_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        results.extend(classify_shop(payload.get("products", []), path.stem, rules))
    return results


def collapse_to_products(rows: Sequence[Result]) -> List[Result]:
    """(shop, source_product_id) 단위로 접는다. variant 판정이 갈리면 review 로."""
    groups: Dict[tuple, List[Result]] = collections.OrderedDict()
    for row in rows:
        groups.setdefault(row.key, []).append(row)
    products: List[Result] = []
    for members in groups.values():
        head = members[0]
        cats = {m.primary_category for m in members}
        if len(members) > 1 and len(cats) > 1:
            merged = Result(
                shop=head.shop, source_product_id=head.source_product_id,
                url=head.url, name_clean=head.name_clean,
                candidates=sorted(c for c in cats if c),
                confidence="review", category_review_reason="variant_disagreement",
                storage=head.storage, halal_status=head.halal_status,
                marketing_flags=head.marketing_flags, channel_flags=head.channel_flags,
                evidence=head.evidence, ignored=head.ignored,
                unmapped_labels=head.unmapped_labels,
            )
            products.append(merged)
        else:
            products.append(head)
    return products


def _pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:5.1f}%" if whole else "    -"


def _counts(rows: Sequence[Result], key) -> collections.Counter:
    return collections.Counter(key(r) for r in rows)


def build_sample(products: Sequence[Result]) -> List[Result]:
    """고정 seed 의 매장 × 카테고리 × 신뢰도 층화 표본."""
    rng = random.Random(SAMPLE_SEED)
    strata: Dict[tuple, List[Result]] = collections.defaultdict(list)
    for row in products:
        strata[(row.shop, row.primary_category, row.confidence)].append(row)

    picked: Dict[tuple, Result] = {}
    for stratum in sorted(strata, key=lambda s: tuple(str(x) for x in s)):
        members = sorted(strata[stratum], key=lambda r: r.key)
        picked.update({m.key: m for m in rng.sample(members, min(2, len(members)))})

    by_category: Dict[str, List[Result]] = collections.defaultdict(list)
    for row in products:
        by_category[row.primary_category or "REVIEW"].append(row)
    for category in sorted(by_category, key=str):
        members = sorted(by_category[category], key=lambda r: r.key)
        have = sum(1 for m in members if m.key in picked)
        need = min(MIN_PER_CATEGORY, len(members)) - have
        if need > 0:
            pool = [m for m in members if m.key not in picked]
            picked.update({m.key: m for m in rng.sample(pool, min(need, len(pool)))})
    return sorted(picked.values(), key=lambda r: (r.primary_category or "", r.shop, r.key))


def write_report(products, rows, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps([p.to_dict() for p in products], ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    sample = build_sample(products)
    with (out_dir / "sample.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=SAMPLE_COLUMNS)
        writer.writeheader()
        for row in sample:
            writer.writerow({
                "shop": row.shop, "source_product_id": row.source_product_id,
                "url": row.url, "name_clean": row.name_clean,
                "primary_category": row.primary_category or "",
                "confidence": row.confidence,
                "evidence": " | ".join(f"{e.field}={e.value}→{'/'.join(e.maps_to)}" for e in row.evidence),
                "ignored": " | ".join(f"{i.value}({i.reason})" for i in row.ignored),
                "verdict": "", "expected_category": "", "notes": "",
            })
    print(f"\n표본 {len(sample)}개 → {out_dir / 'sample.csv'}  (seed {SAMPLE_SEED})")
    print(f"전체 결과 {len(products)}개 → {out_dir / 'results.json'}")


def score(path: Path) -> None:
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    graded = [r for r in rows if (r.get("verdict") or "").strip()]
    if not graded:
        print(f"채점된 행이 없다. {path} 의 verdict 열을 채워라.")
        return
    tally = collections.Counter(r["verdict"].strip().lower() for r in graded)
    correct, incorrect, ambiguous = tally["correct"], tally["incorrect"], tally["ambiguous"]
    strict, loose = correct + incorrect, correct + incorrect + ambiguous
    print(f"채점 {len(graded)}/{len(rows)}행")
    print(f"  정확도(ambiguous 제외)  {_pct(correct, strict)}   {correct}/{strict}   ← 주 지표")
    print(f"  정확도(ambiguous 오답)  {_pct(correct, loose)}   {correct}/{loose}   ← 하한")
    print(f"  ambiguous              {ambiguous} ({_pct(ambiguous, loose)})")
    per = collections.defaultdict(collections.Counter)
    for row in graded:
        per[row.get("primary_category") or "REVIEW"][row["verdict"].strip().lower()] += 1
    print("\n  카테고리별 (ambiguous 제외)")
    for category in sorted(per):
        c, i = per[category]["correct"], per[category]["incorrect"]
        print(f"    {category:24} {_pct(c, c + i)}  {c}/{c + i}"
              f"   ambiguous {per[category]['ambiguous']}")


def summarize(products: List[Result], rows: List[Result], rules: Rules) -> None:
    n_p, n_r = len(products), len(rows)
    print(f"행 {n_r} · 고유 상품 {n_p}\n")

    print("== 신뢰도 " + "-" * 52)
    conf_p, conf_r = _counts(products, lambda r: r.confidence), _counts(rows, lambda r: r.confidence)
    print(f"  {'':10} {'고유 상품':>16}   {'행':>16}")
    for level in ("high", "medium", "low", "review"):
        print(f"  {level:10} {conf_p[level]:6} {_pct(conf_p[level], n_p)}   "
              f"{conf_r[level]:6} {_pct(conf_r[level], n_r)}")

    print("\n== 검토 사유 " + "-" * 49)
    for reason, count in _counts(
        [p for p in products if p.confidence == "review"], lambda r: r.category_review_reason
    ).most_common():
        print(f"  {str(reason):24} {count:6} {_pct(count, n_p)}")

    print("\n== 카테고리 분포 " + "-" * 45)
    cat_p = _counts(products, lambda r: r.primary_category or "(review)")
    cat_r = _counts(rows, lambda r: r.primary_category or "(review)")
    for cid in rules.categories + ["(review)"]:
        print(f"  {cid:24} {cat_p[cid]:6} {_pct(cat_p[cid], n_p)}   {cat_r[cid]:6}")

    print("\n== 매장별 " + "-" * 52)
    print(f"  {'매장':10} {'상품':>6} {'high':>7} {'medium':>7} {'low':>7} {'review':>7}")
    for shop in sorted({p.shop for p in products}):
        subset = [p for p in products if p.shop == shop]
        c = _counts(subset, lambda r: r.confidence)
        print(f"  {shop:10} {len(subset):6} {_pct(c['high'], len(subset))} {_pct(c['medium'], len(subset))}"
              f" {_pct(c['low'], len(subset))} {_pct(c['review'], len(subset))}")

    print("\n== 보관 / 논할랄 " + "-" * 45)
    for label, counter in (("storage", _counts(products, lambda r: r.storage)),
                           ("halal", _counts(products, lambda r: r.halal_status))):
        parts = "  ".join(f"{k} {v}" for k, v in counter.most_common())
        print(f"  {label:10} {parts}")
    sr = _counts([p for p in products if p.storage_review_reason], lambda r: r.storage_review_reason)
    hr = _counts([p for p in products if p.halal_review_reason], lambda r: r.halal_review_reason)
    for label, counter in (("storage 검토", sr), ("halal 검토", hr)):
        if counter:
            print(f"  {label:10} " + "  ".join(f"{k} {v}" for k, v in counter.most_common()))

    print("\n== 미매핑 원본 라벨 " + "-" * 42)
    unmapped = collections.Counter(l for p in products for l in p.unmapped_labels)
    if not unmapped:
        print("  없음")
    for label, count in unmapped.most_common(25):
        print(f"  {count:6}  {label}")

    print("\n== 마케팅 / 채널 신호 " + "-" * 40)
    flags = collections.Counter(f for p in products for f in p.marketing_flags + p.channel_flags)
    print("  " + "  ".join(f"{k} {v}" for k, v in flags.most_common()))


def transition(products: List[Result], shops_dir: Path) -> None:
    """기존 category_ids → 신규 15종 전이표."""
    old: Dict[tuple, List[str]] = {}
    for path in sorted(shops_dir.glob("*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")).get("products", []):
            old[(path.stem, str(item.get("source_product_id") or ""))] = item.get("category_ids") or ["other"]
    table: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for row in products:
        for previous in old.get(row.key, ["other"]):
            table[previous][row.primary_category or f"(review:{row.category_review_reason})"] += 1

    print("\n== 기존 other 의 이동 " + "-" * 40)
    for target, count in table["other"].most_common():
        print(f"  {count:6}  other → {target}")
    print("\n== 기존 카테고리 전체 전이 " + "-" * 35)
    for previous in sorted(table, key=lambda k: -sum(table[k].values())):
        total = sum(table[previous].values())
        top = ", ".join(f"{k} {v}" for k, v in table[previous].most_common(4))
        print(f"  {previous:16} {total:6}  →  {top}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="상세 JSON 과 sample.csv 를 쓸 디렉터리")
    parser.add_argument("--score", type=Path, help="사람이 채점한 sample.csv")
    parser.add_argument("--rules", type=Path, default=ROOT / "config/category_rules.json")
    parser.add_argument("--shops", type=Path, default=ROOT / "data/shops")
    args = parser.parse_args()

    if args.score:
        score(args.score)
        return 0

    for target in (args.report,):
        if target and target.resolve() in (ROOT / "data", ROOT / "public/data"):
            parser.error("data/ 와 public/data/ 에는 쓰지 않는다")

    rules = Rules.load(args.rules)
    rows = load_results(rules, args.shops)
    products = collapse_to_products(rows)
    summarize(products, rows, rules)
    transition(products, args.shops)
    if args.report:
        write_report(products, rows, args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
