from __future__ import annotations

import json
from pathlib import Path

import pytest

from scraper import atomic_json, classified
from scraper.categorize import Rules
from scraper.indexer import build_public_indexes

ROOT = Path(__file__).resolve().parents[1]
RULES = Rules.load(ROOT / "config/category_rules.json")


def product(spid, name="상품", **kwargs):
    base = {"source_product_id": spid, "url": "https://example.test/p", "name_clean": name}
    base.update(kwargs)
    return base


# --- 키 구조 (계약 2·3) ----------------------------------------------------

def test_keys_are_nested_not_concatenated():
    """상품 ID 에 구분자가 섞여도 깨지지 않아야 한다."""
    payload = classified.build(
        {"dkj": [product("12:855:x", source_categories=["면류"])]}, RULES, "t")
    assert payload["results"]["dkj"]["12:855:x"]["c"] == "noodles"


def test_same_id_in_two_shops_stays_separate():
    """dkj 와 shinsunmi 에 실제로 겹치는 ID 가 206건 있다."""
    payload = classified.build({
        "dkj": [product("12855", source_categories=["면류"])],
        "shinsunmi": [product("12855", source_categories=["Kimchi"])],
    }, RULES, "t")
    assert payload["results"]["dkj"]["12855"]["c"] == "noodles"
    assert payload["results"]["shinsunmi"]["12855"]["c"] == "kimchi-sides"


def test_variant_disagreement_is_not_resolved_arbitrarily():
    payload = classified.build({"dkj": [
        product("1", "농심 신라면", source_categories=["면류"]),
        product("1", "종가집 김치", source_categories=["김치"]),
    ]}, RULES, "t")
    entry = payload["results"]["dkj"]["1"]
    assert entry["c"] is None and entry["cf"] == "review"
    assert entry["r"] == "variant_disagreement"


# --- 최소 필드 (계약 10) ---------------------------------------------------

def test_only_runtime_fields_are_stored():
    payload = classified.build({"dkj": [product("1", source_categories=["면류"])]}, RULES, "t")
    assert set(payload["results"]["dkj"]["1"]) <= {"c", "cf", "r"}


def test_classifier_version_is_recorded():
    payload = classified.build({}, RULES, "t")
    assert payload["classifier_version"] == classified.CLASSIFIER_VERSION


def test_real_output_stays_small_enough_to_commit():
    """evidence 를 넣으면 269KB 가 3.8MB 가 된다. 매일 커밋되는 파일이다."""
    path = ROOT / "data/classified.json"
    if not path.exists():
        pytest.skip("classified.json 이 아직 없다")
    assert path.stat().st_size < 1_000_000, path.stat().st_size


# --- 적용 범위 (계약 3·4) --------------------------------------------------

@pytest.mark.parametrize("confidence,expected", [
    ("high", "noodles"), ("medium", "noodles"), ("low", None), ("review", None)])
def test_only_high_and_medium_are_applied(confidence, expected):
    payload = {"results": {"dkj": {"1": {"c": "noodles", "cf": confidence}}}}
    assert classified.applied_category(payload, "dkj", "1") == expected


def test_applied_confidence_contract():
    assert classified.APPLIED_CONFIDENCE == ("high", "medium")


# --- 인덱서 스위치 (계약 1) ------------------------------------------------

def _index_categories(tmp_path, beta):
    out = tmp_path / ("on" if beta else "off")
    build_public_indexes(ROOT / "data", out, beta)
    items = json.loads((out / "search-index.json").read_text(encoding="utf-8"))["items"]
    return {c for item in items for c in item["c"]}


def test_beta_off_matches_the_live_index_byte_for_byte(tmp_path):
    """스위치를 끄면 지금 화면과 같아야 한다. 이것이 롤백의 증거다."""
    build_public_indexes(ROOT / "data", tmp_path, False)
    live = (ROOT / "public/data/search-index.json").read_bytes()
    assert (tmp_path / "search-index.json").read_bytes() == live


def test_beta_on_does_not_mix_old_and_new_categories(tmp_path):
    new = _index_categories(tmp_path, True)
    legacy = {"frozen", "chilled", "sauces", "snacks", "drinks",
              "meat-seafood", "rice-grains", "household"}
    assert not (new & legacy), sorted(new & legacy)
    assert {"seafood-fishcake-dried", "lifestyle-stationery", "other"} <= new


def test_beta_on_sends_low_and_review_to_other(tmp_path):
    """low 는 카테고리가 있는데도 적용하지 않는다. review 는 애초에 없다."""
    payload, _ = classified.load(ROOT / "data/classified.json")
    if not payload.get("results"):
        pytest.skip("classified.json 이 아직 없다")
    build_public_indexes(ROOT / "data", tmp_path, True)
    items = json.loads((tmp_path / "search-index.json").read_text(encoding="utf-8"))["items"]
    by_key = {}
    for item in items:
        shop, spid, _ = item["rid"].split(":", 2)
        by_key.setdefault((shop, spid), []).append(item)

    checked = {"low": 0, "review": 0}
    for shop, bucket in payload["results"].items():
        for spid, entry in bucket.items():
            if entry["cf"] not in ("low", "review"):
                continue
            for item in by_key.get((shop, spid), []):
                assert item["c"] == ["other"], (shop, spid, entry)
            checked[entry["cf"]] += 1
    # low 는 c 가 채워져 있어서, confidence 검사를 빼면 그대로 새 나간다.
    assert checked["low"] > 0 and checked["review"] > 0, checked


# --- 원자적 저장 (계약 4·5) ------------------------------------------------

def test_save_refuses_a_stale_write(tmp_path):
    path = tmp_path / "classified.json"
    token = classified.save(path, {"results": {"a": {}}})
    classified.save(path, {"results": {"b": {}}}, token)
    with pytest.raises(atomic_json.ConcurrentUpdate):
        classified.save(path, {"results": {"c": {}}}, token)


def test_atomic_json_is_not_owned_by_the_image_module():
    """카테고리가 이미지 도메인에 의존하면 안 된다."""
    source = (ROOT / "scraper/classified.py").read_text(encoding="utf-8")
    assert "image_manifest" not in source
    assert "atomic_json" in source


def test_image_manifest_still_uses_the_shared_utility():
    from scraper import image_manifest
    assert image_manifest.ConcurrentUpdate is atomic_json.ConcurrentUpdate


# --- CI --check 가 잡는 것 (계약 5) ---------------------------------------

def _workspace(tmp_path):
    """추적 파일을 복사한 작업 공간. 원본 data/ 는 건드리지 않는다."""
    import shutil
    work = tmp_path / "data"
    shutil.copytree(ROOT / "data", work, ignore=shutil.ignore_patterns("*.lock", "runs", "history"))
    return work


def _check(work, tmp_path):
    import subprocess, sys
    proc = subprocess.run(
        [sys.executable, "-m", "scraper.main", "--check",
         "--output", str(work), "--public-output", str(tmp_path / "pub")],
        cwd=ROOT, capture_output=True, text=True)
    return proc.returncode


def _edit_shop(work, mutate):
    path = work / "shops" / "dkj.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_check_passes_on_untouched_data(tmp_path):
    work = _workspace(tmp_path)
    assert _check(work, tmp_path) == 0


def test_check_catches_a_new_product(tmp_path):
    """재생성을 빠뜨리면 새 상품이 영원히 분류되지 않는다."""
    work = _workspace(tmp_path)

    def add(payload):
        fresh = dict(payload["products"][0])
        fresh["source_product_id"] = "99999999"
        fresh["name_clean"] = "신규 테스트 라면"
        payload["products"].append(fresh)

    _edit_shop(work, add)
    assert _check(work, tmp_path) == 1


def test_check_catches_a_removed_product(tmp_path):
    work = _workspace(tmp_path)
    _edit_shop(work, lambda payload: payload["products"].pop())
    assert _check(work, tmp_path) == 1


def test_check_catches_new_variant_disagreement(tmp_path):
    work = _workspace(tmp_path)

    def split(payload):
        first = dict(payload["products"][0])
        first["source_categories"] = ["면류"]
        first["name_clean"] = "라면"
        other = dict(first)
        other["source_variant_id"] = "v2"
        other["source_categories"] = ["김치"]
        other["name_clean"] = "김치"
        payload["products"][0] = first
        payload["products"].insert(1, other)

    _edit_shop(work, split)
    assert _check(work, tmp_path) == 1


def test_check_catches_a_classifier_version_bump(tmp_path):
    """규칙이 바뀌었는데 재생성하지 않은 경우."""
    work = _workspace(tmp_path)
    path = work / "classified.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["classifier_version"] = "0.9"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    assert _check(work, tmp_path) == 1


def test_lock_files_are_ignored_by_git():
    import subprocess
    if subprocess.run(["git", "rev-parse", "--git-dir"], cwd=ROOT,
                      capture_output=True).returncode != 0:
        pytest.skip("git 저장소가 아니다 (뮤테이션 임시 사본 등)")
    proc = subprocess.run(["git", "check-ignore", "data/classified.json.lock"],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, "lock 파일이 추적된다"
    tracked = subprocess.run(["git", "ls-files", "*.lock"], cwd=ROOT,
                             capture_output=True, text=True)
    assert not tracked.stdout.strip(), tracked.stdout
