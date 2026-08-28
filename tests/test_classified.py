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


def test_store_statement_and_explicit_pork_name_are_stored():
    explicit = product("1", source_categories=["Non-Halal"])
    named = product("2", "돼지국밥", source_categories=["간편식/통조림"])
    unknown = product("3", "우삼겹", source_categories=["정육"])
    payload = classified.build({"dkj": [explicit, named, unknown]}, RULES, "t")

    assert payload["results"]["dkj"]["1"]["h"] == "non_halal"
    assert payload["results"]["dkj"]["2"]["h"] == "non_halal"
    assert "h" not in payload["results"]["dkj"]["3"]


def test_non_halal_variant_does_not_create_a_category_disagreement():
    payload = classified.build({"dkj": [
        product("1", source_categories=["면류", "Non-Halal"]),
        product("1", source_categories=["면류"]),
    ]}, RULES, "t")

    entry = payload["results"]["dkj"]["1"]
    assert entry["c"] == "noodles" and entry["cf"] == "high"
    assert entry["h"] == "non_halal"
    assert entry.get("r") != "variant_disagreement"


def test_category_disagreement_keeps_an_explicit_non_halal_variant():
    payload = classified.build({"dkj": [
        product("1", "농심 신라면", source_categories=["면류", "Non-Halal"]),
        product("1", "종가집 김치", source_categories=["김치"]),
    ]}, RULES, "t")

    entry = payload["results"]["dkj"]["1"]
    assert entry["c"] is None and entry["r"] == "variant_disagreement"
    assert entry["h"] == "non_halal"


# --- 최소 필드 (계약 10) ---------------------------------------------------

def test_only_runtime_fields_are_stored():
    payload = classified.build({"dkj": [product("1", source_categories=["면류"])]}, RULES, "t")
    assert set(payload["results"]["dkj"]["1"]) <= {"c", "cf", "r", "h"}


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


def test_beta_off_recreates_the_legacy_catalogue_without_report_metadata(tmp_path):
    """공개 뒤에도 스위치 하나로 기존 12종과 닫힌 신고 창구로 돌아간다."""
    build_public_indexes(ROOT / "data", tmp_path, False)
    home = json.loads((tmp_path / "home.json").read_text(encoding="utf-8"))
    legacy = json.loads((ROOT / "config/categories.json").read_text(encoding="utf-8"))
    assert home["category_definitions"] == [
        {"id": entry["id"], "ko": entry["ko"], "en": entry["en"]}
        for entry in legacy
    ]
    assert "beta" not in home

    items = json.loads((tmp_path / "search-index.json").read_text(encoding="utf-8"))["items"]
    allowed = {entry["id"] for entry in legacy} | {"other"}
    assert {category for item in items for category in item["c"]} <= allowed


def test_beta_on_does_not_mix_old_and_new_categories(tmp_path):
    new = _index_categories(tmp_path, True)
    legacy = {"frozen", "chilled", "sauces", "snacks", "drinks",
              "meat-seafood", "rice-grains", "household"}
    assert not (new & legacy), sorted(new & legacy)
    assert {"seafood-fishcake-dried", "lifestyle-stationery", "other"} <= new


def test_non_halal_is_a_virtual_category_without_replacing_primary_category(tmp_path):
    build_public_indexes(ROOT / "data", tmp_path, True)
    home = json.loads((tmp_path / "home.json").read_text(encoding="utf-8"))
    assert {entry["id"] for entry in home["category_definitions"]} >= {"meat", "non-halal"}

    virtual = json.loads(
        (tmp_path / "categories" / "non-halal.json").read_text(encoding="utf-8")
    )["items"]
    assert virtual, "논할랄 목록에 실제 상품이 있어야 계약을 검증할 수 있다"
    assert all(item.get("h") == "non_halal" for item in virtual)
    assert all("non-halal" not in item["c"] for item in virtual), "주 카테고리를 덮으면 안 된다"

    primary_ids = {
        item["rid"]
        for path in (tmp_path / "categories").glob("*.json")
        if path.name != "non-halal.json"
        for item in json.loads(path.read_text(encoding="utf-8"))["items"]
    }
    assert {item["rid"] for item in virtual} <= primary_ids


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


# --- 베타 OFF 에서 신고 창구가 완전히 닫히는가 -----------------------------

def _home(tmp_path, beta, api="https://feedback.example/reports", sitekey="0xTEST"):
    import os
    keep = {k: os.environ.get(k) for k in ("REPORT_API_URL", "TURNSTILE_SITEKEY")}
    for key, value in (("REPORT_API_URL", api), ("TURNSTILE_SITEKEY", sitekey)):
        if beta and value:
            os.environ[key] = value
        else:
            os.environ.pop(key, None)
    try:
        build_public_indexes(ROOT / "data", tmp_path, beta)
        return json.loads((tmp_path / "home.json").read_text(encoding="utf-8"))
    finally:
        for key, value in keep.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_beta_off_publishes_no_report_api(tmp_path):
    """① 신고 API 주소가 공개 산출물에 나가지 않는다."""
    home = _home(tmp_path, False)
    assert "beta" not in home
    for path in sorted(tmp_path.rglob("*.json")):
        assert "report" not in path.read_text(encoding="utf-8").lower(), path


def test_beta_on_publishes_the_report_api(tmp_path):
    home = _home(tmp_path, True)
    assert home["beta"]["report_api"] == "https://feedback.example/reports"
    assert home["beta"]["classifier_version"]


def test_report_page_is_inert_without_the_beta_block():
    """② /report 직접 접근이 막힌다. 링크를 숨기는 것만으로는 부족하다."""
    page = (ROOT / "app/report/page.tsx").read_text(encoding="utf-8")
    assert "reportConfigFromHome(homeData)" in page
    assert "if (!reportConfig)" in page
    assert "아직 열리지 않았습니다" in page
    assert "index: false" in page, "접수 페이지가 색인되면 안 된다"


def test_card_report_sheet_only_appears_with_complete_config():
    """③ 카드의 조용한 링크와 같은 화면 신고창이 베타에서만 붙는다."""
    card = (ROOT / "app/components/product-card.tsx").read_text(encoding="utf-8")
    assert "{reportConfig && (" in card
    assert "정보가 잘못됐나요?" in card
    assert "ProductReportDialog" in card
    assert 'lazy(() => import("./product-report-dialog")' in card, "신고하지 않는 방문자에게 폼 코드를 미리 보내면 안 된다"
    assert "/report?rid=" not in card, "상품을 보던 화면에서 이탈시키면 안 된다"
    # 홈은 가볍게 유지하려고 상품 카드를 렌더하지 않는다. 실제 카드가 있는 원격
    # 카탈로그 경로만 신고 설정을 전달해야 한다.
    for path in ("app/category/page.tsx", "app/search/page.tsx"):
        source = (ROOT / path).read_text(encoding="utf-8")
        assert "reportConfig" in source, path
    assert "ProductCard" not in (ROOT / "app/page.tsx").read_text(encoding="utf-8")


def test_beta_home_uses_the_new_category_names(tmp_path):
    """이름 목록과 상품 카테고리가 어긋나면 이름 없는 ID 가 화면에 뜬다."""
    off = {entry["id"] for entry in _home(tmp_path / "off", False)["category_definitions"]}
    on = {entry["id"] for entry in _home(tmp_path / "on", True)["category_definitions"]}
    rules = json.loads((ROOT / "config/category_rules.json").read_text(encoding="utf-8"))
    assert on == {entry["id"] for entry in rules["categories"]} | {"non-halal"}
    assert "frozen" in off and "frozen" not in on


def test_selected_category_uses_the_generated_name_list():
    """선택 화면 제목도 home.json 과 같은 이름을 써야 한다."""
    page = (ROOT / "app/category/page.tsx").read_text(encoding="utf-8")
    catalog = (ROOT / "app/lib/catalog.ts").read_text(encoding="utf-8")
    assert "new Map(home.category_definitions" in page
    assert "categoryLabel(selected)" in page
    assert "export const categoryNames" not in catalog


def test_override_wins_over_the_classifier(tmp_path):
    """순서는 override > high·medium > other 다."""
    from scraper.indexer import _beta_categories
    classified_payload = {"results": {"dkj": {"1": {"c": "noodles", "cf": "high"}}}}
    overrides = {"dkj": {"1": {"category": "ready-meals"}}}
    assert _beta_categories(classified_payload, overrides, "dkj", "1") == ["ready-meals"]
    assert _beta_categories(classified_payload, {}, "dkj", "1") == ["noodles"]
    assert _beta_categories({"results": {}}, {}, "dkj", "1") == ["other"]


def test_override_applies_even_to_low_confidence(tmp_path):
    """사람이 승인한 것은 confidence 와 무관하게 이긴다."""
    from scraper.indexer import _beta_categories
    low = {"results": {"dkj": {"1": {"c": "noodles", "cf": "low"}}}}
    assert _beta_categories(low, {}, "dkj", "1") == ["other"]
    assert _beta_categories(low, {"dkj": {"1": {"category": "meat"}}}, "dkj", "1") == ["meat"]


def test_report_api_needs_both_the_endpoint_and_a_sitekey(tmp_path):
    """둘 중 하나만 있으면 폼이 열려도 제출이 실패한다. 링크를 보이면 안 된다."""
    only_api = _home(tmp_path / "a", True, sitekey="")
    assert only_api["beta"]["report_api"] == ""
    assert only_api["beta"]["turnstile_sitekey"] == ""

    only_key = _home(tmp_path / "b", True, api="")
    assert only_key["beta"]["report_api"] == ""

    both = _home(tmp_path / "c", True)
    assert both["beta"]["report_api"] and both["beta"]["turnstile_sitekey"]


def test_report_page_requires_a_sitekey_too():
    page = (ROOT / "app/report/page.tsx").read_text(encoding="utf-8")
    helper = (ROOT / "app/lib/report.ts").read_text(encoding="utf-8")
    assert "if (!reportConfig)" in page
    assert 'typeof beta.report_api !== "string" || !beta.report_api' in helper
    assert 'typeof beta.turnstile_sitekey !== "string" || !beta.turnstile_sitekey' in helper


def test_form_renders_a_real_turnstile_widget():
    """읽기만 하고 그리지 않으면 실제 공개 신고가 전부 실패한다."""
    form = (ROOT / "app/report/report-form.tsx").read_text(encoding="utf-8")
    assert "challenges.cloudflare.com/turnstile/v0/api.js" in form
    assert "api.render(widget.current" in form
    assert '|| "test"' not in form, "토큰을 지어내면 안 된다"
    assert 'widgetState === "failed"' in form, "실패를 사용자에게 알린다"
    assert 'appearance: "interaction-only"' in form, "사람 확인을 평소에 노출하면 안 된다"


def test_inline_form_labels_are_readable_korean():
    """id 가 아니라 사람이 읽는 말이 화면에 나가야 한다.

    어느 항목을 내놓을지는 test_the_form_only_offers_what_we_can_actually_fix
    가 판정한다. 여기서는 라벨이 붙어 있는지만 본다.
    """
    form = (ROOT / "app/report/report-form.tsx").read_text(encoding="utf-8")
    for label in ("카테고리", "할랄 표시", "사진", "기타"):
        assert f'label: "{label}"' in form
    assert "정보가 잘못됐나요?" in (ROOT / "app/components/product-card.tsx").read_text(encoding="utf-8")


# --- Turnstile 연결 (소스 계약) --------------------------------------------

FORM = (ROOT / "app/report/report-form.tsx").read_text(encoding="utf-8")


def test_already_loaded_script_is_detected_by_the_global():
    """페이지를 나갔다 들어오면 load 이벤트가 다시 오지 않는다.

    dataset 표시에 기대면 최초 로드 때 표시를 남기지 않아 loading 에 멈춘다.
    """
    assert "if (turnstileApi()) {" in FORM
    assert 'setWidgetState("ready");' in FORM
    assert "dataset.loaded" not in FORM


def test_token_is_kept_in_state_from_the_callback():
    assert "const [token, setToken] = useState<string | null>(null);" in FORM
    assert "callback: (issued: string) => setToken(issued)," in FORM


def test_submit_is_locked_until_a_token_arrives():
    """스크립트가 실린 것과 토큰이 발급된 것은 다르다."""
    submit = next(line for line in FORM.splitlines() if 'type="submit"' in line)
    assert "!token" in submit, submit
    assert "widgetState" not in submit, "스크립트 로딩만으로 열면 안 된다"


def test_expired_token_locks_submission_again():
    assert '"expired-callback": () => setToken(null),' in FORM


def test_error_callback_clears_the_token_and_shows_failure():
    error_block = FORM[FORM.index('"error-callback"'):]
    error_block = error_block[:error_block.index("});")]
    assert "setToken(null)" in error_block
    assert 'setWidgetState("failed")' in error_block


def test_submission_uses_the_stored_token_not_a_dom_lookup():
    assert "turnstile_token: token," in FORM
    assert "cf-turnstile-response" not in FORM, "전역 input 을 다시 찾지 않는다"


# --- CI 의 일반 재생성이 라이브 카테고리를 흔들지 않는가 --------------------

def test_ci_regeneration_does_not_reclassify():
    """--reclassify 는 저장된 category_ids 를 현재 규칙으로 다시 계산한다.

    일반 재생성 경로에서 부르면 규칙이나 원본 신호가 바뀔 때마다 베타가
    꺼져 있어도 라이브 카테고리가 흔들린다. 1B 이후 shinsunmi 659개가
    이렇게 움직였다.
    """
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    for line in workflow.splitlines():
        stripped = line.strip()
        if stripped.startswith("run:") and "scraper.main" in stripped:
            assert "--reclassify" not in stripped, stripped


def test_ci_regeneration_writes_to_the_committed_public_dir():
    """--public-output 을 명시하지 않으면 무엇과 대조하는지 불분명해진다."""
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    regenerate = [
        line.strip() for line in workflow.splitlines()
        if line.strip().startswith("run:") and "--check" in line
    ]
    assert regenerate, "재생성 단계가 없다"
    assert all("--public-output public/data" in line for line in regenerate), regenerate
    assert "git diff --exit-code -- public/data" in workflow


def test_ci_regenerates_the_same_category_beta_as_the_daily_workflow():
    """PR 검사는 일일 수집과 같은 스위치·신고 설정으로 공개 파일을 만들어야 한다."""
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    regenerate = [
        line.strip() for line in workflow.splitlines()
        if line.strip().startswith("run: python -m scraper.main") and "--check" in line
    ]
    assert len(regenerate) == 1, regenerate
    assert "--beta-categories" in regenerate[0]
    assert "REPORT_API_URL: https://feedback.korea-in-uae.com/reports" in workflow
    assert "TURNSTILE_SITEKEY: 0x4AAAAAAEZecCzjaKXlkTl2" in workflow


def test_daily_collection_keeps_the_category_beta_enabled():
    """오늘 공개한 베타가 다음 cron에서 옛 12종으로 되돌아가면 안 된다."""
    workflow = (ROOT / ".github/workflows/scrape.yml").read_text(encoding="utf-8")
    commands = [
        line.strip() for line in workflow.splitlines()
        if line.strip().startswith("run: python -m scraper.main")
    ]
    assert commands, "일일 수집의 공개 인덱스 생성 단계가 없다"
    assert all("--beta-categories" in command for command in commands), commands
    assert all("--public-output public/data" in command for command in commands), commands


def test_daily_collection_publishes_the_complete_report_configuration():
    """신고 주소와 sitekey 중 하나만 빠져도 카드의 신고 링크가 조용히 사라진다."""
    workflow = (ROOT / ".github/workflows/scrape.yml").read_text(encoding="utf-8")
    index_commands = [
        line for line in workflow.splitlines()
        if line.strip().startswith("run: python -m scraper.main")
    ]
    assert index_commands
    assert workflow.count(
        "REPORT_API_URL: https://feedback.korea-in-uae.com/reports"
    ) == len(index_commands)
    assert workflow.count(
        "TURNSTILE_SITEKEY: 0x4AAAAAAEZecCzjaKXlkTl2"
    ) == len(index_commands)


def test_beta_off_keeps_stored_category_ids_even_when_rules_moved():
    """저장된 category_ids 와 현재 규칙의 결과가 달라도 OFF 면 저장된 값을 쓴다."""
    from scraper.normalize import classify_categories

    definitions = json.loads((ROOT / "config/categories.json").read_text(encoding="utf-8"))
    drifted = None
    for path in sorted((ROOT / "data/shops").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        shop = payload.get("meta", {}).get("shop") or path.stem
        for item in payload.get("products", []):
            stored = item.get("category_ids") or ["other"]
            fresh = classify_categories(
                item.get("name_clean") or item.get("name_raw") or "",
                item.get("source_categories") or [], definitions, shop)
            if sorted(stored) != sorted(fresh):
                drifted = (shop, item, stored, fresh)
                break
        if drifted:
            break
    if drifted is None:
        pytest.skip("현재 데이터에는 어긋난 상품이 없다")

    shop, item, stored, fresh = drifted
    from scraper.indexer import _compact_product
    compact = _compact_product(shop, item, None, None, None)
    assert compact["c"] == stored, f"OFF 인데 재계산됐다: {stored} → {compact['c']}"
    assert compact["c"] != fresh


def test_halal_override_marks_products_the_shop_did_not_label():
    """매장이 표시를 빠뜨린 돼지고기가 기본 화면에 새면 안 된다.

    분류기는 매장이 명시한 것만 non_halal 로 본다. 표시가 없는 상품은
    사람이 override 로 넣는 것 말고는 막을 방법이 없다.
    """
    from scraper.indexer import _compact_product
    product = {"source_product_id": "15420", "name_clean": "[Canada] 항정살 200g", "url": "u"}
    classified_payload = {"results": {"dkj": {"15420": {"c": "meat", "cf": "high"}}}}

    without = _compact_product("dkj", product, None, classified_payload, {})
    assert "h" not in without, "지금 상태를 고정한다. 매장 표시가 없으면 분류기는 못 잡는다"

    with_override = _compact_product(
        "dkj", product, None, classified_payload, {"dkj": {"15420": {"halal": "non_halal"}}}
    )
    assert with_override["h"] == "non_halal"


def test_halal_override_does_not_hide_products_it_was_not_asked_to():
    """반례. override 가 다른 상품이나 카테고리 승인까지 논할랄로 만들면 안 된다."""
    from scraper.indexer import _compact_product
    classified_payload = {"results": {"dkj": {"999": {"c": "meat", "cf": "high"}}}}
    overrides = {"dkj": {"15420": {"halal": "non_halal"}}}

    other = _compact_product(
        "dkj", {"source_product_id": "999", "name_clean": "소등심", "url": "u"},
        None, classified_payload, overrides,
    )
    assert "h" not in other, "다른 상품까지 숨기면 안 된다"

    category_only = _compact_product(
        "dkj", {"source_product_id": "999", "name_clean": "소등심", "url": "u"},
        None, classified_payload, {"dkj": {"999": {"category": "meat"}}},
    )
    assert "h" not in category_only, "카테고리 승인이 논할랄 표시로 새면 안 된다"
