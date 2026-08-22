from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("category_dry_run", ROOT / "scripts/category_dry_run.py")
dry_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dry_run)

from scraper.categorize import Evidence, Result, Rules  # noqa: E402
import collections
import re

RULES = Rules.load(ROOT / "config/category_rules.json")


def row(shop, spid, category, confidence="high"):
    return Result(shop=shop, source_product_id=spid, url="u", name_clean="n",
                  primary_category=category, candidates=[category] if category else [],
                  confidence=confidence)


# --- 읽기 전용 ------------------------------------------------------------

def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_dry_run_does_not_touch_data_directories(tmp_path):
    before = {name: _tree_digest(ROOT / name) for name in ("data", "public/data")}
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/category_dry_run.py"), "--report", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    after = {name: _tree_digest(ROOT / name) for name in ("data", "public/data")}
    assert before == after, "dry-run 이 저장 데이터를 건드렸다"


def test_dry_run_makes_no_network_calls(monkeypatch, tmp_path):
    import socket

    def forbidden(*args, **kwargs):  # pragma: no cover - 실패 경로
        raise AssertionError("dry-run 은 네트워크를 쓰지 않는다")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    results = dry_run.load_results(RULES, ROOT / "data/shops")
    assert results


def test_report_refuses_to_write_into_data():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/category_dry_run.py"), "--report", str(ROOT / "data")],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode != 0
    assert "data/" in proc.stderr


# --- 고유 상품 키 ---------------------------------------------------------

def test_unique_key_is_scoped_by_shop():
    """dkj 와 shinsunmi 는 source_product_id 206건이 겹친다."""
    rows = [row("dkj", "12855", "meat"), row("shinsunmi", "12855", "produce")]
    products = dry_run.collapse_to_products(rows)
    assert len(products) == 2, "매장이 다른 상품이 합쳐졌다"
    assert {p.key for p in products} == {("dkj", "12855"), ("shinsunmi", "12855")}


def test_real_data_has_cross_shop_id_collisions():
    """이 계약이 가상이 아님을 실제 데이터로 고정한다."""
    seen = {}
    for path in (ROOT / "data/shops").glob("*.json"):
        for item in json.loads(path.read_text(encoding="utf-8"))["products"]:
            seen.setdefault(str(item["source_product_id"]), set()).add(path.stem)
    assert sum(1 for shops in seen.values() if len(shops) > 1) > 0


def test_variant_disagreement_is_reported_not_averaged():
    rows = [row("asaks", "9", "noodles"), row("asaks", "9", "snacks-bakery-desserts")]
    products = dry_run.collapse_to_products(rows)
    assert len(products) == 1
    assert products[0].confidence == "review"
    assert products[0].category_review_reason == "variant_disagreement"
    assert products[0].primary_category is None, "첫 variant 를 대표로 쓰면 안 된다"
    assert products[0].candidates == ["noodles", "snacks-bakery-desserts"]


def test_agreeing_variants_collapse_quietly():
    rows = [row("asaks", "9", "noodles"), row("asaks", "9", "noodles")]
    products = dry_run.collapse_to_products(rows)
    assert len(products) == 1 and products[0].confidence == "high"


# --- 표본 ----------------------------------------------------------------

def test_sample_is_reproducible_with_fixed_seed():
    products = dry_run.collapse_to_products(dry_run.load_results(RULES, ROOT / "data/shops"))
    first = [r.key for r in dry_run.build_sample(products)]
    second = [r.key for r in dry_run.build_sample(products)]
    assert first == second and len(first) > 0


def test_sample_csv_has_human_grading_columns(tmp_path):
    products = dry_run.collapse_to_products(dry_run.load_results(RULES, ROOT / "data/shops"))
    dry_run.write_report(products, products, tmp_path)
    with (tmp_path / "sample.csv").open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert {"verdict", "expected_category", "notes"} <= set(reader.fieldnames)
        assert next(reader)["verdict"] == ""


def test_score_reports_both_ambiguous_denominators(tmp_path, capsys):
    path = tmp_path / "sample.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=dry_run.DIAGNOSE_COLUMNS)
        writer.writeheader()
        for verdict in ["correct"] * 8 + ["incorrect"] * 2 + ["ambiguous"] * 10:
            writer.writerow({"primary_category": "noodles", "verdict": verdict,
                             "notes": "taxonomy_gap" if verdict == "ambiguous" else "",
                             "expected_category": "meat" if verdict == "incorrect" else ""})
    dry_run.score(path, RULES)
    out = capsys.readouterr().out
    assert "80.0%" in out, "ambiguous 제외 분모"
    assert "40.0%" in out, "ambiguous 를 오답으로 본 하한"
    assert "ambiguous 10" in out


def test_transition_totals_match_source_counts():
    """전이표 합계가 원본 합계와 어긋나면 안 된다 (행·고유 각각)."""
    products = dry_run.collapse_to_products(dry_run.load_results(RULES, ROOT / "data/shops"))
    table = dry_run.transition_table(products, ROOT / "data/shops")

    expect_products, expect_rows = collections.Counter(), collections.Counter()
    for path in sorted((ROOT / "data/shops").glob("*.json")):
        grouped = collections.defaultdict(list)
        for item in json.loads(path.read_text(encoding="utf-8"))["products"]:
            grouped[(path.stem, str(item["source_product_id"]))].append(
                item.get("category_ids") or ["other"]
            )
        for variants in grouped.values():
            for previous in dict.fromkeys(c for cats in variants for c in cats):
                expect_products[previous] += 1
                expect_rows[previous] += sum(1 for cats in variants if previous in cats)

    for previous, entry in table.items():
        assert sum(entry["products"].values()) == expect_products[previous], previous
        assert sum(entry["rows"].values()) == expect_rows[previous], previous
    assert set(table) == set(expect_products)


def test_other_is_reported_on_both_bases():
    products = dry_run.collapse_to_products(dry_run.load_results(RULES, ROOT / "data/shops"))
    other = dry_run.transition_table(products, ROOT / "data/shops")["other"]
    products_total, rows_total = sum(other["products"].values()), sum(other["rows"].values())
    assert products_total == 1159 and rows_total == 1174, "행 기준과 고유 기준이 실제로 다르다"
    assert products_total != rows_total


# --- 보호 경로 ------------------------------------------------------------

@pytest.mark.parametrize("target", ["data", "data/out", "data/a/b/c",
                                    "public/data", "public/data/out"])
def test_report_refuses_protected_subpaths(target):
    assert dry_run.is_protected(ROOT / target), target


@pytest.mark.parametrize("target", ["out", "out/1d", "public/images"])
def test_report_allows_other_paths(target):
    assert not dry_run.is_protected(ROOT / target), target


def test_report_subpath_is_refused_end_to_end():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/category_dry_run.py"), "--report", str(ROOT / "data/out")],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode != 0 and not (ROOT / "data/out").exists()


# --- variant 축 병합 ------------------------------------------------------

def _variant(shop, spid, **kwargs):
    return Result(shop=shop, source_product_id=spid, url="u", name_clean="n",
                  primary_category="noodles", candidates=["noodles"], confidence="high", **kwargs)


def test_variant_storage_disagreement_is_recorded():
    rows = [_variant("asaks", "9", storage="frozen"), _variant("asaks", "9", storage="chilled")]
    merged = dry_run.collapse_to_products(rows)[0]
    assert merged.primary_category == "noodles", "카테고리는 합의했다"
    assert merged.storage == "unknown"
    assert merged.storage_review_reason.startswith("variant_storage_disagreement")


def test_variant_halal_disagreement_keeps_store_statement():
    rows = [_variant("asaks", "9", halal_status="non_halal"), _variant("asaks", "9")]
    merged = dry_run.collapse_to_products(rows)[0]
    assert merged.halal_status == "non_halal", "한 variant 의 매장 표시를 잃으면 안 된다"
    assert merged.halal_review_reason.startswith("variant_halal_disagreement")


def test_variant_flags_are_unioned_not_taken_from_first_row():
    rows = [_variant("asaks", "9", marketing_flags=["new"]),
            _variant("asaks", "9", marketing_flags=["promotion"], channel_flags=["sales_channel"])]
    merged = dry_run.collapse_to_products(rows)[0]
    assert set(merged.marketing_flags) == {"new", "promotion"}
    assert merged.channel_flags == ["sales_channel"]


def test_variant_evidence_is_unioned():
    a = Evidence("source_tags", "면류", "specific", ("noodles",))
    b = Evidence("source_collections", "라면/컵라면", "specific", ("noodles",))
    rows = [_variant("asaks", "9", evidence=[a]), _variant("asaks", "9", evidence=[b])]
    merged = dry_run.collapse_to_products(rows)[0]
    assert merged.evidence == [a, b]


# --- 충돌 유형 분해 -------------------------------------------------------

@pytest.mark.parametrize(
    "labels,expected",
    [
        ({"Instant & Ready Meals", "Instant Ramyun"}, "parent_child"),
        ({"Kitchen Essentials", "Seaweed"}, "noisy_collection"),
        ({"Beverages", "Milk"}, "taxonomy_overlap"),
        ({"Drinks & Beverages", "Snacks & Sweets"}, "genuine_conflict"),
    ],
)
def test_conflicts_are_decomposed_by_type(labels, expected):
    cats = {c for label in labels for c in RULES.labels[label]["c"]}
    assert RULES.classify_conflict(labels, cats) == expected


def test_parent_child_resolves_to_medium_keeping_parent_evidence():
    """1D.1: 하위 라벨이 이긴다. high 가 아니라 medium 이고 상위 근거는 보존한다."""
    from scraper.categorize import classify
    result = classify(
        {"source_product_id": "1", "url": "u", "name_clean": "신라면",
         "source_product_type": "Instant Ramyun", "source_tags": ["Instant & Ready Meals"]},
        "1004", RULES,
    )
    assert result.primary_category == "noodles"
    assert result.confidence == "medium", "충돌을 거쳐 나온 판정을 high 로 올리지 않는다"
    assert result.resolution_reason == "parent_child_precedence"
    assert result.conflict_class == "parent_child"
    values = {e.value for e in result.evidence}
    assert "Instant & Ready Meals" in values, "상위 근거를 삭제하면 안 된다"
    assert any(i.value == "Instant & Ready Meals" and i.reason == "outranked_by_child"
               for i in result.ignored)


@pytest.mark.parametrize(
    "signals",
    [
        {"source_product_type": "Beverages", "source_tags": ["Milk"]},
        {"source_product_type": "Drinks & Beverages", "source_tags": ["Snacks & Sweets"]},
    ],
)
def test_other_conflict_types_stay_in_review(signals):
    """1D.1 은 parent_child 만 푼다. 나머지 102건은 건드리지 않는다."""
    from scraper.categorize import classify
    payload = {"source_product_id": "1", "url": "u", "name_clean": "무관한 이름"}
    payload.update(signals)
    result = classify(payload, "1004", RULES)
    assert result.confidence == "review"
    assert result.primary_category is None
    assert result.resolution_reason is None
    assert result.conflict_class in {"noisy_collection", "taxonomy_overlap", "genuine_conflict"}


# --- 진단 표본 ------------------------------------------------------------

def _baseline(tmp_path, entries):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return path


def _base_entry(shop, spid, **kwargs):
    entry = {"shop": shop, "source_product_id": spid, "primary_category": None,
             "confidence": "review", "category_review_reason": "unresolved_broad",
             "conflict_class": None}
    entry.update(kwargs)
    return entry


def test_diagnose_groups_only_include_changed_products(tmp_path):
    unchanged = row("dkj", "1", "noodles")
    resolved = Result(shop="dkj", source_product_id="2", url="u", name_clean="n",
                      primary_category="noodles", confidence="medium",
                      resolution_reason="parent_child_precedence")
    base = _baseline(tmp_path, [
        _base_entry("dkj", "1", primary_category="noodles", confidence="high",
                    category_review_reason=None),
        _base_entry("dkj", "2"),
    ])
    groups = dry_run.diagnose_groups([unchanged, resolved], base)
    assert [r.key for r, _ in groups["A_parent_child_resolved"]] == [("dkj", "2")]
    assert all(not members for name, members in groups.items()
               if name != "A_parent_child_resolved")


def test_diagnose_separates_parent_child_from_name_resolution(tmp_path):
    by_parent = Result(shop="dkj", source_product_id="1", url="u", name_clean="n",
                       primary_category="noodles", confidence="medium",
                       resolution_reason="parent_child_precedence")
    by_name = Result(shop="dkj", source_product_id="2", url="u", name_clean="n",
                     primary_category="produce", confidence="medium")
    base = _baseline(tmp_path, [
        _base_entry("dkj", "1", category_review_reason="conflicting_specific",
                    conflict_class="parent_child"),
        _base_entry("dkj", "2"),
    ])
    groups = dry_run.diagnose_groups([by_parent, by_name], base)
    assert len(groups["A_parent_child_resolved"]) == 1
    assert len(groups["B_name_resolved_broad"]) == 1


def test_diagnose_catches_products_narrowed_into_review(tmp_path):
    """규칙을 좁혀서 판정을 잃은 상품도 검증 대상이다."""
    lost = Result(shop="dkj", source_product_id="1", url="u", name_clean="n",
                  confidence="review", category_review_reason="unresolved_broad")
    base = _baseline(tmp_path, [
        _base_entry("dkj", "1", primary_category="produce", confidence="medium",
                    category_review_reason=None)])
    groups = dry_run.diagnose_groups([lost], base)
    assert len(groups["D_narrowed_to_review"]) == 1


def _synthetic_world(tmp_path):
    """합성 baseline + 결과. 일일 상품 데이터에 기대지 않는다."""
    products = [
        Result(shop="s", source_product_id="a", url="u", name_clean="n",
               primary_category="noodles", candidates=["noodles"], confidence="medium",
               conflict_class="parent_child", resolution_reason="parent_child_precedence"),
        Result(shop="s", source_product_id="b", url="u", name_clean="n",
               primary_category="produce", candidates=["produce"], confidence="medium"),
        Result(shop="s", source_product_id="c", url="u", name_clean="n",
               confidence="review", category_review_reason="conflicting_specific",
               candidates=["seaweed", "household-kitchen"], conflict_class="noisy_collection"),
        Result(shop="s", source_product_id="d", url="u", name_clean="n",
               confidence="review", category_review_reason="unresolved_broad"),
        Result(shop="s", source_product_id="e", url="u", name_clean="n",
               primary_category="meat", candidates=["meat"], confidence="high"),
    ]
    base = _baseline(tmp_path, [
        _base_entry("s", "a", category_review_reason="conflicting_specific",
                    conflict_class="parent_child"),
        _base_entry("s", "b"),
        _base_entry("s", "c", category_review_reason="conflicting_specific",
                    conflict_class="parent_child"),
        _base_entry("s", "d", primary_category="produce", confidence="medium",
                    category_review_reason=None),
        _base_entry("s", "e", primary_category="meat", confidence="high",
                    category_review_reason=None),
    ])
    return products, base


def test_diagnose_csv_carries_the_new_decision_fields(tmp_path):
    products, base = _synthetic_world(tmp_path)
    dry_run.write_diagnosis(products, base, tmp_path)
    with (tmp_path / "diagnose.csv").open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert {"resolution_reason", "conflict_class", "category_review_reason",
                "candidates", "old_category", "old_confidence", "group"} <= set(reader.fieldnames)
        rows = list(reader)
    assert {r["group"] for r in rows} == {
        "A_parent_child_resolved", "B_name_resolved_broad",
        "C_reclassified_noisy", "D_narrowed_to_review"}
    assert all(r["verdict"] == "" for r in rows)


def test_parent_child_population_splits_into_resolved_and_review(tmp_path):
    """불변식만 본다. 실제 109/17 은 매일 바뀌므로 보고서에 적는다."""
    products, base = _synthetic_world(tmp_path)
    groups = dry_run.diagnose_groups(products, base)
    original = sum(1 for r in dry_run.load_baseline(base).values()
                   if r.get("conflict_class") == "parent_child")
    resolved = len(groups["A_parent_child_resolved"])
    reclassified = len(groups["C_reclassified_noisy"])
    assert resolved + reclassified == original
    assert resolved and reclassified, "두 갈래가 모두 나와야 의미 있는 검사다"


def test_baseline_loader_accepts_both_shapes(tmp_path):
    entries = [_base_entry("s", "1")]
    plain = tmp_path / "plain.json"
    plain.write_text(json.dumps(entries), encoding="utf-8")
    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text(json.dumps({"schema": [], "results": entries}), encoding="utf-8")
    assert dry_run.load_baseline(plain) == dry_run.load_baseline(wrapped)


def test_default_baseline_is_tracked_by_git():
    """out/ 는 gitignore 대상이라 깨끗한 checkout 에서 재현되지 않는다."""
    default = ROOT / "tests/fixtures/v1-baseline-compact.json"
    assert default.exists(), "기본 baseline 이 저장소에 없다"
    if subprocess.run(["git", "rev-parse", "--git-dir"], cwd=ROOT,
                      capture_output=True).returncode != 0:
        pytest.skip("git 저장소가 아니다 (clean-checkout 모사 등)")
    ignored = subprocess.run(["git", "check-ignore", str(default)],
                             cwd=ROOT, capture_output=True, text=True)
    assert ignored.returncode != 0, f"{default} 가 gitignore 대상이다"
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", str(default)],
                             cwd=ROOT, capture_output=True, text=True)
    assert tracked.returncode == 0, f"{default} 가 추적되지 않는다"


def test_no_test_reads_gitignored_output_directory():
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        assert not re.search(r'ROOT\s*/\s*[\'"]out', path.read_text(encoding="utf-8")), path


# --- 채점 집계 ------------------------------------------------------------

def _graded(tmp_path, rows):
    path = tmp_path / "diagnose.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=dry_run.DIAGNOSE_COLUMNS)
        writer.writeheader()
        for group, category, verdict in rows:
            writer.writerow({"group": group, "primary_category": category,
                             "verdict": verdict,
                             "notes": "taxonomy_gap" if verdict == "ambiguous" else "",
                             "expected_category": "meat" if verdict == "incorrect" else ""})
    return path


def test_score_reports_per_group_accuracy(tmp_path, capsys):
    path = _graded(tmp_path, (
        [("A_parent_child_resolved", "noodles", "correct")] * 8
        + [("A_parent_child_resolved", "noodles", "incorrect")] * 2
        + [("B_name_resolved_broad", "produce", "correct")] * 5
        + [("B_name_resolved_broad", "produce", "ambiguous")] * 5
    ))
    dry_run.score(path, RULES)
    out = capsys.readouterr().out
    assert "집단별" in out
    assert "A_parent_child_resolved" in out and "B_name_resolved_broad" in out
    assert "80.0%" in out, "A 집단의 ambiguous 제외 정확도"
    assert "100.0%" in out, "B 집단은 오답이 없다"
    assert "50.0%" in out, "B 집단의 하한 (ambiguous 를 오답으로)"


def test_score_rejects_unknown_verdicts(tmp_path, capsys):
    path = _graded(tmp_path, [
        ("A_parent_child_resolved", "noodles", "correct"),
        ("A_parent_child_resolved", "noodles", "맞음"),
        ("A_parent_child_resolved", "noodles", "yes"),
        ("A_parent_child_resolved", "noodles", ""),
    ])
    assert dry_run.score(path, RULES) == 1, "입력 오류가 있으면 집계하지 않는다"
    out = capsys.readouterr().out
    assert "허용되지 않는 verdict='맞음'" in out
    assert "허용되지 않는 verdict='yes'" in out
    assert "입력 오류 2" in out and "미채점 1" in out


def test_score_accepts_mixed_case_verdicts(tmp_path, capsys):
    path = _graded(tmp_path, [("A", "noodles", "CORRECT"), ("A", "noodles", " Correct ")])
    assert dry_run.score(path, RULES) == 0
    assert "채점 2" in capsys.readouterr().out


# --- 채점 입력 검증 -------------------------------------------------------

def _rows(tmp_path, rows):
    path = tmp_path / "graded.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=dry_run.DIAGNOSE_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({"shop": "s", "source_product_id": "1",
                             "group": "A", "primary_category": "noodles", **row})
    return path


def test_incorrect_requires_expected_category(tmp_path, capsys):
    path = _rows(tmp_path, [{"verdict": "incorrect"}])
    assert dry_run.score(path, RULES) == 1
    out = capsys.readouterr().out
    assert "expected_category 가 비었다" in out
    assert "집계하지 않는다" in out


def test_expected_category_must_be_a_known_id(tmp_path, capsys):
    path = _rows(tmp_path, [{"verdict": "incorrect", "expected_category": "frozen"}])
    assert dry_run.score(path, RULES) == 1
    assert "없는 카테고리 ID" in capsys.readouterr().out


def test_ambiguous_requires_a_taxonomy_note(tmp_path, capsys):
    path = _rows(tmp_path, [{"verdict": "ambiguous", "notes": "몰라서"}])
    assert dry_run.score(path, RULES) == 1
    assert "taxonomy_overlap 또는 taxonomy_gap" in capsys.readouterr().out


@pytest.mark.parametrize("note", ["taxonomy_overlap", "taxonomy_gap"])
def test_ambiguous_accepts_both_taxonomy_notes(tmp_path, note):
    path = _rows(tmp_path, [{"verdict": "correct"}, {"verdict": "ambiguous", "notes": note}])
    assert dry_run.score(path, RULES) == 0


def test_bad_verdict_fails_the_run(tmp_path, capsys):
    path = _rows(tmp_path, [{"verdict": "correct"}, {"verdict": "맞음"}])
    assert dry_run.score(path, RULES) == 1
    assert "허용되지 않는 verdict" in capsys.readouterr().out


def test_expected_category_without_verdict_is_an_error(tmp_path, capsys):
    path = _rows(tmp_path, [{"verdict": "", "expected_category": "meat"}])
    assert dry_run.score(path, RULES) == 1
    assert "verdict 없이" in capsys.readouterr().out


def test_clean_input_succeeds_and_counts_blanks(tmp_path, capsys):
    path = _rows(tmp_path, [
        {"verdict": "correct"},
        {"verdict": "incorrect", "expected_category": "meat"},
        {"verdict": "ambiguous", "notes": "taxonomy_gap"},
        {"verdict": ""},
    ])
    assert dry_run.score(path, RULES) == 0
    out = capsys.readouterr().out
    assert "채점 3" in out and "미채점 1" in out and "입력 오류 0" in out


def test_score_cli_exits_non_zero_on_bad_input(tmp_path):
    path = _rows(tmp_path, [{"verdict": "incorrect"}])
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/category_dry_run.py"), "--score", str(path)],
        cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 1, proc.stdout


# --- row_id 병합 ----------------------------------------------------------

def _pair(tmp_path, graded_rows, original_rows=None):
    original_rows = original_rows or [
        {"row_id": "1", "shop": "s", "source_product_id": "a", "primary_category": "noodles"},
        {"row_id": "2", "shop": "s", "source_product_id": "b", "primary_category": "meat"},
    ]
    original = tmp_path / "diagnose.csv"
    with original.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=dry_run.DIAGNOSE_COLUMNS)
        writer.writeheader()
        writer.writerows(original_rows)
    graded = tmp_path / "graded.csv"
    with graded.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=dry_run.GRADING_COLUMNS)
        writer.writeheader()
        writer.writerows(graded_rows)
    return graded, original


def test_merge_writes_grades_back_by_row_id(tmp_path):
    graded, original = _pair(tmp_path, [
        {"row_id": "2", "verdict": "incorrect", "expected_category": "produce"},
        {"row_id": "1", "verdict": "correct"},
    ])
    assert dry_run.merge_grades(graded, original) == 0
    merged = {r["row_id"]: r for r in csv.DictReader(original.open(encoding="utf-8"))}
    assert merged["1"]["verdict"] == "correct"
    assert merged["2"]["expected_category"] == "produce", "순서가 달라도 row_id 로 붙는다"
    assert merged["2"]["primary_category"] == "meat", "원본 열이 덮이면 안 된다"


def test_merge_rejects_duplicate_row_id(tmp_path, capsys):
    graded, original = _pair(tmp_path, [
        {"row_id": "1", "verdict": "correct"},
        {"row_id": "1", "verdict": "correct"},
        {"row_id": "2", "verdict": "correct"},
    ])
    assert dry_run.merge_grades(graded, original) == 1
    assert "2번 나온다" in capsys.readouterr().out


def test_merge_rejects_missing_row(tmp_path, capsys):
    graded, original = _pair(tmp_path, [{"row_id": "1", "verdict": "correct"}])
    assert dry_run.merge_grades(graded, original) == 1
    assert "채점본에 없다" in capsys.readouterr().out


def test_merge_rejects_unknown_row_id(tmp_path, capsys):
    graded, original = _pair(tmp_path, [
        {"row_id": "1", "verdict": "correct"},
        {"row_id": "2", "verdict": "correct"},
        {"row_id": "99", "verdict": "correct"},
    ])
    assert dry_run.merge_grades(graded, original) == 1
    assert "알 수 없는 row_id=99" in capsys.readouterr().out


def test_merge_rejects_row_id_pointing_at_a_different_product(tmp_path, capsys):
    """AI 가 행을 재정렬하며 내용이 밀리면 잡아야 한다."""
    graded, original = _pair(tmp_path, [
        {"row_id": "1", "shop": "s", "source_product_id": "b", "verdict": "correct"},
        {"row_id": "2", "shop": "s", "source_product_id": "a", "verdict": "correct"},
    ])
    assert dry_run.merge_grades(graded, original) == 1
    assert "원본과 다르다" in capsys.readouterr().out


def test_merge_failure_leaves_the_original_untouched(tmp_path):
    graded, original = _pair(tmp_path, [{"row_id": "99", "verdict": "correct"}])
    before = original.read_text(encoding="utf-8")
    assert dry_run.merge_grades(graded, original) == 1
    assert original.read_text(encoding="utf-8") == before


def test_grading_csv_keeps_the_judgement_context(tmp_path):
    products, base = _synthetic_world(tmp_path)
    dry_run.write_diagnosis(products, base, tmp_path)
    with (tmp_path / "grading.csv").open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == dry_run.GRADING_COLUMNS
        rows = list(reader)
    assert {"url", "evidence", "candidates", "old_category", "conflict_class",
            "category_review_reason"} <= set(dry_run.GRADING_COLUMNS)
    assert all(r["row_id"] for r in rows)
    assert len({r["row_id"] for r in rows}) == len(rows)


def test_final_sample_excludes_the_development_sample(tmp_path):
    """규칙을 고칠 때 쓴 상품으로 최종 정확도를 재면 안 된다."""
    products = dry_run.collapse_to_products(dry_run.load_results(RULES, ROOT / "data/shops"))
    first = dry_run.build_sample(products, seed=1)
    seen = {r.key for r in first}
    second = dry_run.build_sample(products, seed=2, exclude=seen)
    assert second, "제외 후에도 표본이 남아야 한다"
    assert not ({r.key for r in second} & seen), "개발 표본이 최종 표본에 섞였다"


def test_sample_seed_changes_the_draw(tmp_path):
    products = dry_run.collapse_to_products(dry_run.load_results(RULES, ROOT / "data/shops"))
    assert [r.key for r in dry_run.build_sample(products, seed=1)] \
        != [r.key for r in dry_run.build_sample(products, seed=2)]


def test_read_keys_round_trips_a_sample_csv(tmp_path):
    path = tmp_path / "sample.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=dry_run.DIAGNOSE_COLUMNS)
        writer.writeheader()
        writer.writerow({"shop": "dkj", "source_product_id": "12855"})
    assert dry_run.read_keys(path) == {("dkj", "12855")}
