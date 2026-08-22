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

from scraper.categorize import Result, Rules  # noqa: E402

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
        writer = csv.DictWriter(handle, fieldnames=dry_run.SAMPLE_COLUMNS)
        writer.writeheader()
        for verdict in ["correct"] * 8 + ["incorrect"] * 2 + ["ambiguous"] * 10:
            writer.writerow({"primary_category": "noodles", "verdict": verdict})
    dry_run.score(path)
    out = capsys.readouterr().out
    assert "80.0%" in out, "ambiguous 제외 분모"
    assert "40.0%" in out, "ambiguous 를 오답으로 본 하한"
    assert "ambiguous              10" in out
