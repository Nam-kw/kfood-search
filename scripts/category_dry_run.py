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
from typing import Any, Dict, List, Optional, Sequence, Tuple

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


def is_protected(target: Path) -> bool:
    """data/ · public/data/ 와 그 모든 하위 경로를 거부한다."""
    resolved = Path(target).resolve()
    for name in ("data", "public/data"):
        guarded = (ROOT / name).resolve()
        if resolved == guarded or guarded in resolved.parents:
            return True
    return False


def load_results(rules: Rules, shops_dir: Path) -> List[Result]:
    results: List[Result] = []
    for path in sorted(shops_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        results.extend(classify_shop(payload.get("products", []), path.stem, rules))
    return results


def _merge_axes(members: Sequence[Result], merged: Result) -> None:
    """카테고리 외 축도 합치거나 불일치를 기록한다. 첫 행을 대표로 쓰지 않는다."""
    storages = {m.storage for m in members}
    if len(storages) == 1:
        merged.storage = members[0].storage
        merged.storage_review_reason = members[0].storage_review_reason
    else:
        merged.storage = "unknown"
        merged.storage_review_reason = "variant_storage_disagreement:" + ",".join(sorted(storages))

    halals = {m.halal_status for m in members}
    if len(halals) == 1:
        merged.halal_status = members[0].halal_status
        merged.halal_review_reason = members[0].halal_review_reason
    else:
        # 한 variant 라도 매장이 논할랄로 표시했으면 그 상품은 논할랄이다.
        merged.halal_status = "non_halal" if "non_halal" in halals else "unknown"
        merged.halal_review_reason = "variant_halal_disagreement:" + ",".join(sorted(halals))

    def union(attr):
        seen = []
        for member in members:
            for item in getattr(member, attr):
                if item not in seen:
                    seen.append(item)
        return seen

    merged.marketing_flags = union("marketing_flags")
    merged.channel_flags = union("channel_flags")
    merged.evidence = union("evidence")
    merged.ignored = union("ignored")
    merged.unmapped_labels = union("unmapped_labels")


def collapse_to_products(rows: Sequence[Result]) -> List[Result]:
    """(shop, source_product_id) 단위로 접는다. 축마다 불일치를 따로 본다."""
    groups: Dict[tuple, List[Result]] = collections.OrderedDict()
    for row in rows:
        groups.setdefault(row.key, []).append(row)

    products: List[Result] = []
    for members in groups.values():
        head = members[0]
        if len(members) == 1:
            products.append(head)
            continue
        cats = {m.primary_category for m in members}
        merged = Result(
            shop=head.shop, source_product_id=head.source_product_id,
            url=head.url, name_clean=head.name_clean,
        )
        if len(cats) > 1:
            merged.candidates = sorted(c for c in cats if c)
            merged.confidence = "review"
            merged.category_review_reason = "variant_disagreement"
        else:
            merged.primary_category = head.primary_category
            merged.candidates = head.candidates
            merged.confidence = head.confidence
            merged.category_review_reason = head.category_review_reason
            merged.conflict_class = head.conflict_class
        _merge_axes(members, merged)
        products.append(merged)
    return products


def _pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:5.1f}%" if whole else "    -"


def _counts(rows: Sequence[Result], key) -> collections.Counter:
    return collections.Counter(key(r) for r in rows)


def build_sample(products: Sequence[Result], seed: int = SAMPLE_SEED,
                 exclude: Optional[set] = None) -> List[Result]:
    """고정 seed 의 매장 × 카테고리 × 신뢰도 층화 표본.

    exclude 는 개발 표본으로 이미 본 상품이다. 규칙을 고칠 때 쓴 상품으로
    최종 정확도를 재면 시험문제를 미리 보고 푸는 셈이 된다.
    """
    if exclude:
        products = [p for p in products if p.key not in exclude]
    rng = random.Random(seed)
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


def read_keys(path: Path) -> set:
    """이전 표본 CSV 에서 (shop, source_product_id) 를 읽는다."""
    with Path(path).open(encoding="utf-8") as handle:
        return {(r["shop"], r["source_product_id"]) for r in csv.DictReader(handle)}


def write_report(products, rows, out_dir: Path, seed: int = SAMPLE_SEED,
                 exclude: Optional[set] = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps([p.to_dict() for p in products], ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    sample = build_sample(products, seed=seed, exclude=exclude)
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
    print(f"\n표본 {len(sample)}개 → {out_dir / 'sample.csv'}  (seed {seed}"
          + (f", 개발 표본 {len(exclude)}개 제외)" if exclude else ")"))
    print(f"전체 결과 {len(products)}개 → {out_dir / 'results.json'}")


GRADING_COLUMNS = [
    "row_id", "group", "shop", "source_product_id", "name_clean", "url",
    "old_category", "primary_category", "confidence", "category_review_reason",
    "conflict_class", "candidates", "evidence",
    "verdict", "expected_category", "notes",
]

GRADED_FIELDS = ("verdict", "expected_category", "notes")

DIAGNOSE_COLUMNS = [
    "row_id", "group", "shop", "source_product_id", "url", "name_clean",
    "old_category", "old_confidence", "old_review_reason",
    "primary_category", "candidates", "confidence",
    "resolution_reason", "conflict_class", "category_review_reason",
    "evidence", "ignored",
    "verdict", "expected_category", "notes",
]


def load_baseline(path: Path) -> Dict[tuple, Dict[str, Any]]:
    """compact fixture 와 전체 results.json 을 모두 받는다."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = payload["results"] if isinstance(payload, dict) else payload
    return {(r["shop"], r["source_product_id"]): r for r in entries}


def diagnose_groups(products, baseline_path: Path):
    """v1 대비 실제로 바뀐 집단만 모은다. 바뀌지 않은 상품은 검증 대상이 아니다."""
    old = load_baseline(baseline_path)
    groups: Dict[str, List] = collections.OrderedDict(
        (name, []) for name in ("A_parent_child_resolved", "B_name_resolved_broad",
                                "C_reclassified_noisy", "D_narrowed_to_review")
    )
    for row in products:
        was = old.get(row.key)
        if was is None:
            continue
        if was["confidence"] == "review" and row.confidence != "review":
            if row.resolution_reason == "parent_child_precedence":
                groups["A_parent_child_resolved"].append((row, was))
            elif was["category_review_reason"] == "unresolved_broad":
                groups["B_name_resolved_broad"].append((row, was))
        elif was["confidence"] != "review" and row.confidence == "review":
            groups["D_narrowed_to_review"].append((row, was))
        if (was.get("conflict_class") == "parent_child"
                and row.conflict_class == "noisy_collection"):
            groups["C_reclassified_noisy"].append((row, was))
    return groups


def write_diagnosis(products, baseline_path: Path, out_dir: Path, per_group: int = 45) -> None:
    groups = diagnose_groups(products, baseline_path)
    rng = random.Random(SAMPLE_SEED)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n== 진단 표본 (seed {SAMPLE_SEED}) " + "-" * 33)
    print(f"  {'집단':26} {'모집단':>6} {'표본':>6}")
    picked = []
    for name, members in groups.items():
        members = sorted(members, key=lambda pair: pair[0].key)
        take = members if len(members) <= per_group else rng.sample(members, per_group)
        print(f"  {name:26} {len(members):6} {len(take):6}")
        picked.extend((name, row, was) for row, was in sorted(take, key=lambda p: p[0].key))

    path = out_dir / "diagnose.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=DIAGNOSE_COLUMNS)
        writer.writeheader()
        for row_id, (name, row, was) in enumerate(picked, start=1):
            writer.writerow({
                "row_id": row_id, "group": name, "shop": row.shop,
                "source_product_id": row.source_product_id,
                "url": row.url, "name_clean": row.name_clean,
                "old_category": was["primary_category"] or "",
                "old_confidence": was["confidence"],
                "old_review_reason": was["category_review_reason"] or "",
                "primary_category": row.primary_category or "",
                "candidates": "/".join(row.candidates),
                "confidence": row.confidence,
                "resolution_reason": row.resolution_reason or "",
                "conflict_class": row.conflict_class or "",
                "category_review_reason": row.category_review_reason or "",
                "evidence": " | ".join(
                    f"{e.field}={e.value}→{'/'.join(e.maps_to)}" for e in row.evidence),
                "ignored": " | ".join(f"{i.value}({i.reason})" for i in row.ignored),
                "verdict": "", "expected_category": "", "notes": "",
            })
    grading = out_dir / "grading.csv"
    with path.open(encoding="utf-8") as source, \
            grading.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=GRADING_COLUMNS)
        writer.writeheader()
        for row in csv.DictReader(source):
            writer.writerow({key: row[key] for key in GRADING_COLUMNS})
    print(f"\n  {len(picked)}행 → {path}")
    print(f"  {len(picked)}행 → {grading}   (채점용, {len(GRADING_COLUMNS)}열)")


def merge_grades(graded_path: Path, original_path: Path) -> int:
    """row_id 로만 합친다. 중복·누락·알 수 없는 row_id 는 실패다."""
    original = list(csv.DictReader(original_path.open(encoding="utf-8")))
    by_id = {row["row_id"]: row for row in original}
    problems: List[str] = []

    seen: Dict[str, int] = collections.Counter()
    for number, row in enumerate(csv.DictReader(graded_path.open(encoding="utf-8")), start=2):
        row_id = (row.get("row_id") or "").strip()
        if not row_id:
            problems.append(f"{number}행 row_id 가 비었다")
            continue
        seen[row_id] += 1
        target = by_id.get(row_id)
        if target is None:
            problems.append(f"{number}행 알 수 없는 row_id={row_id}")
            continue
        for key in ("shop", "source_product_id"):
            if (row.get(key) or "").strip() and row[key].strip() != target[key]:
                problems.append(
                    f"{number}행 row_id={row_id} 의 {key} 가 원본과 다르다"
                    f" ('{row[key].strip()}' vs '{target[key]}')")
        for key in GRADED_FIELDS:
            target[key] = (row.get(key) or "").strip()

    problems += [f"row_id={rid} 가 {count}번 나온다" for rid, count in seen.items() if count > 1]
    problems += [f"row_id={rid} 가 채점본에 없다" for rid in by_id if rid not in seen]

    if problems:
        print(f"== 병합 실패 ({len(problems)}건) " + "-" * 38)
        for message in problems[:30]:
            print(f"  ✗ {message}")
        if len(problems) > 30:
            print(f"  … 그 밖 {len(problems) - 30}건")
        return 1

    with original_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=original[0].keys())
        writer.writeheader()
        writer.writerows(original)
    print(f"병합 완료 {len(original)}행 → {original_path}\n")
    return 0


VERDICTS = ("correct", "incorrect", "ambiguous")


def _accuracy(tally: collections.Counter) -> Tuple[int, int, int]:
    return tally["correct"], tally["correct"] + tally["incorrect"], sum(
        tally[v] for v in VERDICTS)


def _print_accuracy(label: str, tally: collections.Counter, width: int = 24) -> None:
    correct, strict, loose = _accuracy(tally)
    print(f"  {label:{width}} {_pct(correct, strict)} {correct:4}/{strict:<4}"
          f"  하한 {_pct(correct, loose)}  ambiguous {tally['ambiguous']}")


def score(path: Path, rules: "Rules") -> int:
    """채점 입력을 검증하고 집계한다. 입력 오류가 있으면 비영 종료한다."""
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    valid_ids = set(rules.categories)
    graded, errors, blank = [], [], 0
    for number, row in enumerate(rows, start=2):     # 1행은 헤더
        verdict = (row.get("verdict") or "").strip().lower()
        expected = (row.get("expected_category") or "").strip()
        where = f"{number}행 [{row.get('shop', '')}:{row.get('source_product_id', '')}]"
        if not verdict:
            blank += 1
            if expected:
                errors.append(f"{where} verdict 없이 expected_category='{expected}'")
            continue
        if verdict not in VERDICTS:
            errors.append(f"{where} 허용되지 않는 verdict='{verdict}'"
                          f" (허용 {'|'.join(VERDICTS)})")
            continue
        if verdict == "incorrect" and not expected:
            errors.append(f"{where} incorrect 인데 expected_category 가 비었다")
            continue
        if expected and expected not in valid_ids:
            errors.append(f"{where} 없는 카테고리 ID expected_category='{expected}'")
            continue
        if verdict == "ambiguous":
            note = (row.get("notes") or "").strip()
            if note not in ("taxonomy_overlap", "taxonomy_gap"):
                errors.append(f"{where} ambiguous 는 notes 에 "
                              f"taxonomy_overlap 또는 taxonomy_gap 이 필요하다 (지금 '{note}')")
                continue
        row["verdict"] = verdict
        graded.append(row)

    print(f"전체 {len(rows)}행 · 채점 {len(graded)} · 미채점 {blank} · 입력 오류 {len(errors)}")
    if errors:
        print("\n== 채점 입력 오류 " + "-" * 44)
        for message in errors[:30]:
            print(f"  ✗ {message}")
        if len(errors) > 30:
            print(f"  … 그 밖 {len(errors) - 30}건")
        print("\n입력 오류가 있어 집계하지 않는다. 고친 뒤 다시 실행해라.")
        return 1
    if not graded:
        print(f"채점된 행이 없다. {path} 의 verdict 열을 채워라.")
        return 1

    overall = collections.Counter(r["verdict"] for r in graded)
    print("\n== 전체 " + "-" * 54)
    _print_accuracy("전체", overall)
    print("  주 지표 = ambiguous 제외 · 하한 = ambiguous 를 오답으로 봄")

    for key, title in (("group", "집단별"), ("primary_category", "카테고리별")):
        if not any(r.get(key) for r in graded):
            continue
        per = collections.defaultdict(collections.Counter)
        for row in graded:
            per[row.get(key) or "(review)"][row["verdict"]] += 1
        print(f"\n== {title} " + "-" * 52)
        for name in sorted(per):
            _print_accuracy(name, per[name], width=26)
    return 0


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

    conflicts = [p for p in products if p.category_review_reason == "conflicting_specific"]
    if conflicts:
        print("\n== 충돌 유형 분해 (해소하지 않음) " + "-" * 30)
        for kind, count in _counts(conflicts, lambda r: r.conflict_class).most_common():
            print(f"  {str(kind):24} {count:6} {_pct(count, len(conflicts))}")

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


def transition_table(products: Sequence[Result], shops_dir: Path) -> Dict[str, Dict[str, Any]]:
    """기존 category_ids → 신규 15종. 행·고유 상품 두 기준을 함께 낸다."""
    old_rows: Dict[tuple, List[List[str]]] = collections.defaultdict(list)
    for path in sorted(shops_dir.glob("*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")).get("products", []):
            key = (path.stem, str(item.get("source_product_id") or ""))
            old_rows[key].append(item.get("category_ids") or ["other"])

    table: Dict[str, Dict[str, Any]] = {}
    for row in products:
        variants = old_rows.get(row.key) or [["other"]]
        target = row.primary_category or f"(review:{row.category_review_reason})"
        for previous in dict.fromkeys(c for cats in variants for c in cats):
            entry = table.setdefault(previous, {"products": collections.Counter(),
                                                "rows": collections.Counter()})
            entry["products"][target] += 1
            entry["rows"][target] += sum(1 for cats in variants if previous in cats)
    return table


def transition(products: List[Result], shops_dir: Path) -> None:
    table = transition_table(products, shops_dir)
    other = table.get("other", {"products": collections.Counter(), "rows": collections.Counter()})
    total_p, total_r = sum(other["products"].values()), sum(other["rows"].values())
    classified = sum(v for k, v in other["products"].items() if not k.startswith("(review"))
    review = total_p - classified

    print(f"\n== 기존 other 의 이동 " + "-" * 40)
    print(f"  기준        고유 상품 {total_p}      행 {total_r}")
    print(f"  분류 성공   {classified:6} {_pct(classified, total_p)}      review {review}")
    for target, count in other["products"].most_common():
        print(f"    {count:6} {other['rows'][target]:6}  other → {target}")

    print("\n== 기존 카테고리 전체 전이 " + "-" * 35)
    print(f"  {'기존':16} {'고유':>6} {'행':>6}   상위 이동")
    for previous in sorted(table, key=lambda k: -sum(table[k]["products"].values())):
        entry = table[previous]
        top = ", ".join(f"{k} {v}" for k, v in entry["products"].most_common(4))
        print(f"  {previous:16} {sum(entry['products'].values()):6} "
              f"{sum(entry['rows'].values()):6}   {top}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="상세 JSON 과 sample.csv 를 쓸 디렉터리")
    parser.add_argument("--score", type=Path, help="사람이 채점한 CSV")
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED, help="표본 seed")
    parser.add_argument("--exclude", type=Path,
                        help="이 CSV 의 상품을 표본에서 뺀다 (개발 표본 재사용 방지)")
    parser.add_argument("--merge", type=Path, help="채점본 CSV. row_id 로 --into 에 합친다")
    parser.add_argument("--into", type=Path, help="--merge 가 갱신할 원본 diagnose.csv")
    parser.add_argument("--diagnose", type=Path, help="변경 집단만 뽑을 디렉터리")
    parser.add_argument("--baseline", type=Path, default=ROOT / "tests/fixtures/v1-baseline-compact.json",
                        help="--diagnose 가 대조할 이전 results.json")
    parser.add_argument("--rules", type=Path, default=ROOT / "config/category_rules.json")
    parser.add_argument("--shops", type=Path, default=ROOT / "data/shops")
    args = parser.parse_args()

    if args.merge:
        if not args.into:
            parser.error("--merge 는 --into 가 필요하다")
        if is_protected(args.into):
            parser.error("data/ 와 public/data/ 아래에는 쓰지 않는다")
        failed = merge_grades(args.merge, args.into)
        return failed or score(args.into, Rules.load(args.rules))
    if args.score:
        return score(args.score, Rules.load(args.rules))

    for target in (args.report, args.diagnose):
        if target and is_protected(target):
            parser.error("data/ 와 public/data/ 아래에는 쓰지 않는다")

    rules = Rules.load(args.rules)
    rows = load_results(rules, args.shops)
    products = collapse_to_products(rows)
    summarize(products, rows, rules)
    transition(products, args.shops)
    if args.report:
        write_report(products, rows, args.report, seed=args.seed,
                     exclude=read_keys(args.exclude) if args.exclude else None)
    if args.diagnose:
        if not args.baseline.exists():
            parser.error(f"대조할 baseline 이 없다: {args.baseline}")
        write_diagnosis(products, args.baseline, args.diagnose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
