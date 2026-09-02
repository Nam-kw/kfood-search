"""신고 Worker 와 운영 명령의 계약. 통합 동작은 PR 3 E2E 에서 본다."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "worker-feedback/src/index.ts"
MIGRATION = ROOT / "worker-feedback/migrations/0001_init.sql"
SOURCE = WORKER.read_text(encoding="utf-8")
SQL = MIGRATION.read_text(encoding="utf-8")
REPORTS = (ROOT / "scripts/reports.py").read_text(encoding="utf-8")
PLAN = (ROOT / "docs/category-beta-plan.md").read_text(encoding="utf-8")


# --- 본 사이트와의 분리 -----------------------------------------------------

def test_worker_is_separate_from_the_main_site():
    raw = (ROOT / "worker-feedback/wrangler.jsonc").read_text(encoding="utf-8")
    config = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    assert config["name"] != "korea-in-uae"
    assert config["workers_dev"] is False


def test_main_site_has_no_d1_binding():
    """신고 저장소가 본 사이트 Worker 에 붙으면 장애가 옮는다."""
    for path in (ROOT / "worker/index.ts", ROOT / "scripts/configure-worker-deploy.mjs"):
        assert "d1_databases" not in path.read_text(encoding="utf-8"), path


def test_app_typecheck_excludes_the_worker():
    """Worker 런타임 타입이 브라우저 코드를 덮으면 안 된다."""
    config = json.loads((ROOT / "tsconfig.json").read_text(encoding="utf-8"))
    assert "worker-feedback" in config.get("exclude", [])


# --- Origin (계약 9) --------------------------------------------------------

def test_origin_is_an_exact_allowlist_not_a_substring_match():
    assert "ALLOWED_ORIGINS = new Set([" in SOURCE
    assert '"https://korea-in-uae.com",' in SOURCE
    assert "ALLOWED_ORIGINS.has(origin)" in SOURCE
    for bad in (".endsWith(", ".includes("):
        assert f"origin{bad}" not in SOURCE, bad


def test_page_url_keeps_only_the_same_origin_path():
    assert "allowed(parsed.origin, env)" in SOURCE
    assert "parsed.pathname + parsed.search" in SOURCE


# --- rate limit (계약 1) ----------------------------------------------------

def test_reporter_hash_is_hmac_of_day_and_ip_only():
    """rid·issue_type 이 섞이면 IP 기준 시간당 건수를 셀 수 없다."""
    body = SOURCE[SOURCE.index("export async function reporterHash"):]
    body = body[:body.index("\n}")]
    assert '"HMAC"' in body and "${day}|${ip}" in body
    assert "issueType" not in body


def test_dedupe_key_is_separate_from_the_rate_limit_key():
    assert "reporterHash(env.REPORTER_HASH_SECRET, day, ip)" in SOURCE
    assert "${ip}|${rid}|${issueType}" in SOURCE


def test_raw_ip_is_never_inserted():
    insert = SOURCE[SOURCE.index("INSERT INTO reports"):SOURCE.index("'new')")]
    assert " ip," not in insert and "(ip" not in insert


# --- 입력 검증 (계약 7·8) ---------------------------------------------------

def test_turnstile_is_verified_on_the_server():
    assert "challenges.cloudflare.com/turnstile/v0/siteverify" in SOURCE
    assert "outcome.success !== true" in SOURCE


def test_non_halal_is_accepted_now_that_it_has_a_processing_path():
    """처리 경로 없이 열면 접수만 되고 아무것도 안 고쳐진다.

    승인이 override 의 `halal` 로 들어가고 인덱서가 그걸 읽는 것까지
    이어져야 이 항목을 열 자격이 생긴다. 셋을 한 테스트에서 묶어 확인한다.
    """
    types = SOURCE[SOURCE.index("const ISSUE_TYPES"):]
    types = types[:types.index("]);")]
    assert '"non_halal"' in types, "워커가 받지 않으면 폼이 400 을 받는다"
    assert '"halal": NON_HALAL' in REPORTS, "승인이 override 에 기록돼야 한다"
    indexer = (ROOT / "scraper/indexer.py").read_text(encoding="utf-8")
    assert 'approved.get("halal")' in indexer, "override 를 읽지 않으면 화면이 안 바뀐다"


def test_the_form_only_offers_what_we_can_actually_fix():
    """고를 것이 많으면 신고를 안 한다. 매장 원본 값은 우리가 못 고친다."""
    form = (ROOT / "app/report/report-form.tsx").read_text(encoding="utf-8")
    offered = form[form.index("const ISSUE_TYPES"):]
    offered = offered[:offered.index("];")]
    for shown in ("wrong_category", "non_halal", "wrong_image", "other"):
        assert f'"{shown}"' in offered, shown
    for hidden in ("wrong_price", "wrong_availability", "wrong_name"):
        assert f'"{hidden}"' not in offered, f"{hidden} 는 매장 값이라 폼에서 뺀다"
    types = SOURCE[SOURCE.index("const ISSUE_TYPES"):]
    types = types[:types.index("]);")]
    for hidden in ("wrong_price", "wrong_availability", "wrong_name"):
        assert f'"{hidden}"' in types, "이미 저장된 신고가 있으므로 워커는 계속 받는다"


def test_product_report_reasons_are_structured_for_the_operator():
    types = SOURCE[SOURCE.index("const ISSUE_TYPES"):]
    types = types[:types.index("]);")]
    for issue_type in (
        "wrong_category", "wrong_price", "wrong_availability",
        "wrong_name", "wrong_image", "other",
    ):
        assert f'"{issue_type}"' in types


def test_suggested_category_is_whitelisted():
    assert "CATEGORIES.has(suggested)" in SOURCE
    block = SOURCE[SOURCE.index("const CATEGORIES"):SOURCE.index("const COMMENT_MAX")]
    listed = set(re.findall(r'"([a-z][a-z-]+)"', block))
    rules = json.loads((ROOT / "config/category_rules.json").read_text(encoding="utf-8"))
    assert listed == {entry["id"] for entry in rules["categories"]}


def test_comment_has_a_length_cap():
    assert "COMMENT_MAX = 200" in SOURCE
    assert "comment.length > COMMENT_MAX" in SOURCE


# --- 마이그레이션 (계약 10) --------------------------------------------------

def test_migration_is_safe_to_rerun():
    assert SQL.count("IF NOT EXISTS") == SQL.count("CREATE ")


def test_migration_creates_the_operator_query_indexes():
    for column in ("status", "created_at", "reporter_hash"):
        assert re.search(rf"CREATE INDEX IF NOT EXISTS \w+\s+ON reports\({column}", SQL), column


def test_dedupe_is_enforced_by_a_unique_index():
    assert "CREATE UNIQUE INDEX IF NOT EXISTS reports_dedupe" in SQL


# --- 운영 명령 (계약 2·3·6) --------------------------------------------------

def test_rid_is_looked_up_not_parsed():
    """상품 ID 에 구분자가 섞이면 문자열을 자르는 방식은 깨진다."""
    assert "def product_index" in REPORTS
    assert "rid.split" not in REPORTS and "rid.partition" not in REPORTS


def test_approval_refuses_a_rid_that_no_longer_exists():
    assert "현재 상품 데이터에 없다. 승인하지 않는다" in REPORTS


def test_override_uses_a_nested_key():
    assert 'payload["overrides"].setdefault(product["shop"], {})' in REPORTS
    # setdefault 로 합친다. 덮어쓰면 같은 상품의 카테고리·할랄 승인 중
    # 나중 것이 앞의 것을 지운다.
    assert 'bucket.setdefault(product["source_product_id"], {})' in REPORTS
    assert 'bucket[product["source_product_id"]] =' not in REPORTS


def test_status_flow_has_a_pending_apply_step():
    """승인 직후 PR 이나 배포가 실패할 수 있다."""
    assert "accepted_pending_apply" in REPORTS
    applied = REPORTS[REPORTS.index("def cmd_mark_applied"):]
    assert "status = 'accepted_pending_apply'" in applied, "재실행 시 중복 방지"


def test_overrides_are_saved_atomically():
    assert "atomic_json.save_json(OVERRIDES" in REPORTS


def test_non_halal_has_its_own_queue_and_no_auto_change():
    assert "def cmd_non_halal" in REPORTS
    assert "상품 정보를 자동으로 바꾸지 않는다" in REPORTS


def test_patterns_needs_repetition_before_proposing_a_rule_change():
    """한 건으로 규칙을 바꾸지 않는다."""
    assert "HAVING n >=" in REPORTS


# --- 로컬 시험 전용 Origin 이 배포로 새지 않는가 ---------------------------

def _config():
    raw = (ROOT / "worker-feedback/wrangler.jsonc").read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))


def test_extra_origin_is_never_in_the_production_config():
    """시험용 Origin 이 production 으로 새면 아무 사이트나 신고를 넣을 수 있다."""
    config = _config()
    assert "EXTRA_ORIGIN" not in json.dumps(config.get("vars", {}))
    # top-level 은 production 설정이다. preview 에만 있어야 한다.
    top_level = {k: v for k, v in config.items() if k != "env"}
    assert "EXTRA_ORIGIN" not in json.dumps(top_level)
    assert "EXTRA_ORIGIN" in json.dumps(config["env"]["preview"]["vars"])


def test_dev_vars_are_not_committed():
    import subprocess
    tracked = subprocess.run(["git", "ls-files", "worker-feedback/.dev.vars"],
                             cwd=ROOT, capture_output=True, text=True)
    if tracked.returncode != 0:
        pytest.skip("git 저장소가 아니다")
    assert not tracked.stdout.strip(), "로컬 시험용 변수가 커밋됐다"


def test_allowed_origin_check_is_a_single_function():
    """두 곳에서 따로 검사하면 한쪽만 고쳐지는 사고가 난다."""
    assert "function allowed(origin: string | null, env: Env): origin is string" in SOURCE
    assert SOURCE.count("ALLOWED_ORIGINS.has(") == 1


def test_database_id_is_set_and_is_not_a_secret():
    raw = (ROOT / "worker-feedback/wrangler.jsonc").read_text(encoding="utf-8")
    config = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    database_id = config["d1_databases"][0]["database_id"]
    assert database_id and "PLACEHOLDER" not in database_id


def test_preview_env_exists_for_prelaunch_verification():
    """기본은 workers_dev 를 끈 채로 두고, 사전 검증만 별도 환경에서 한다."""
    raw = (ROOT / "worker-feedback/wrangler.jsonc").read_text(encoding="utf-8")
    config = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    assert config["workers_dev"] is False
    preview = config["env"]["preview"]
    assert preview["workers_dev"] is True
    # 환경은 top-level 바인딩을 물려받지 않는다. 빠지면 배포는 되고 저장이 죽는다.
    assert preview["d1_databases"][0]["binding"] == "DB"
    assert preview["d1_databases"][0]["database_id"] == \
        config["d1_databases"][0]["database_id"]


# --- Turnstile 서버 검증 (계약 1) -------------------------------------------

def test_siteverify_checks_action_and_hostname_not_just_success():
    """success 만 보면 다른 화면·다른 호스트의 토큰이 그대로 통한다."""
    assert 'const TURNSTILE_ACTION = "product_report";' in SOURCE
    assert "outcome.success !== true" in SOURCE
    assert "outcome.action !== TURNSTILE_ACTION" in SOURCE
    assert "allowedHosts.includes(outcome.hostname)" in SOURCE


def test_missing_hostname_allowlist_fails_closed():
    """설정이 없으면 검사할 근거가 없다. 열어두지 않는다."""
    assert "if (!allowedHosts.length) return false;" in SOURCE


def test_siteverify_failures_are_fail_closed():
    verify = SOURCE[SOURCE.index("async function verifyTurnstile"):SOURCE.index("export default {")]
    assert "AbortSignal.timeout(SITEVERIFY_TIMEOUT_MS)" in verify, "무한 대기 금지"
    assert "if (!response.ok) return false;" in verify, "HTTP 오류"
    assert verify.count("} catch {\n    return false;\n  }") >= 1, "네트워크·JSON 오류"
    assert "token.length > TOKEN_MAX" in verify and "TOKEN_MAX = 2048" in SOURCE


def test_production_hostnames_exclude_localhost():
    config = _config()
    production = config["vars"]["TURNSTILE_HOSTNAMES"].split()
    assert production == ["korea-in-uae.com"], production
    assert "localhost" not in production


def test_preview_and_production_do_not_share_turnstile_settings():
    config = _config()
    preview = config["env"]["preview"]["vars"]
    assert preview["TURNSTILE_HOSTNAMES"] != config["vars"]["TURNSTILE_HOSTNAMES"]
    assert "TURNSTILE_TEST_MODE" not in config["vars"]
    assert preview["TURNSTILE_TEST_MODE"] == "1"


def test_preview_test_mode_requires_cloudflare_testing_marker():
    """preview 도 success 만 보지 않고 공개 시험 키의 명시적 표시를 확인한다."""
    assert 'env.TURNSTILE_TEST_MODE === "1"' in SOURCE
    assert "outcome.metadata?.result_with_testing_key === true" in SOURCE


def test_pr4_turnstile_runbook_appears_exactly_once_and_in_order():
    """문구 존재만 검사하면 문서가 수천 번 복제돼도 테스트가 통과한다."""
    markers = (
        "### preview 구간 — 테스트 키로만",
        "### production 구간 — 여기서부터 실제 키",
        "### Turnstile 검증 계약",
        "action      product_report",
    )
    for marker in markers:
        assert PLAN.count(marker) == 1, f"PR 4 계획 문구가 중복되거나 빠졌다: {marker!r}"
    assert [PLAN.index(marker) for marker in markers] == sorted(
        PLAN.index(marker) for marker in markers
    )


# --- 위젯 재설정 (계약 2) ----------------------------------------------------

FORM = (ROOT / "app/report/report-form.tsx").read_text(encoding="utf-8")


def test_widget_sets_the_same_action_the_server_requires():
    assert 'const TURNSTILE_ACTION = "product_report";' in FORM
    assert "action: TURNSTILE_ACTION," in FORM


def test_widget_id_is_kept_for_reset():
    assert "widgetId = useRef<string | undefined>(undefined)" in FORM
    assert "widgetId.current = api.render(" in FORM


def test_failed_submission_resets_the_widget():
    """실패한 요청의 토큰은 이미 소모됐다. 그대로 다시 보내면 또 막힌다."""
    assert "turnstileApi()?.reset(widgetId.current)" in FORM
    reset = FORM[FORM.index("const resetWidget"):]
    reset = reset[:reset.index("};")]
    assert "setToken(null)" in reset
    submit = FORM[FORM.index("const submit ="):]
    assert submit.count("resetWidget();") == 2, "HTTP 실패와 예외 양쪽에서 재설정한다"


def _reports_module():
    """운영 명령을 모듈로 불러온다. scripts/ 는 패키지가 아니라 경로로 연다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("reports_cli", ROOT / "scripts/reports.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_accepting_a_non_halal_report_actually_closes_the_loop(tmp_path, monkeypatch):
    """소스 문자열 검사로는 병합 로직의 실수를 못 잡는다. 한 번 돌려본다.

    승인이 override 에 `halal` 로 들어가고, 인덱서가 그것을 읽어 화면에서
    숨기는 것까지 한 테스트에서 이어 확인한다. 둘을 따로 보면 사이가 끊겨도
    양쪽 다 통과한다.
    """
    from argparse import Namespace
    from scraper.indexer import _compact_product

    reports = _reports_module()
    overrides = tmp_path / "category-overrides.json"
    monkeypatch.setattr(reports, "OVERRIDES", overrides)
    monkeypatch.setattr(reports, "ROOT", tmp_path)  # 마지막 안내 출력이 상대경로를 만든다
    monkeypatch.setattr(reports, "query", lambda sql, local: (
        [{"id": 4, "rid": "dkj:15420:_", "status": "new"}] if sql.lstrip().startswith("SELECT") else []
    ))
    monkeypatch.setattr(reports, "product_index",
                        lambda: {"dkj:15420:_": {"shop": "dkj", "source_product_id": "15420"}})

    assert reports.cmd_accept(Namespace(id="4", category="non_halal", local=True)) == 0

    entry = json.loads(overrides.read_text(encoding="utf-8"))["overrides"]["dkj"]["15420"]
    assert entry["halal"] == "non_halal"
    assert "category" not in entry, "논할랄 승인이 카테고리를 지어내면 안 된다"

    product = {"source_product_id": "15420", "name_clean": "[Canada] 항정살 200g", "url": "u"}
    classified = {"results": {"dkj": {"15420": {"c": "meat", "cf": "high"}}}}
    assert _compact_product("dkj", product, None, classified, {"dkj": {"15420": entry}})["h"] == "non_halal"


def test_accepting_both_kinds_does_not_erase_the_earlier_one(tmp_path, monkeypatch):
    """반례. 한 상품에 카테고리와 논할랄 승인이 함께 필요할 수 있다."""
    from argparse import Namespace

    reports = _reports_module()
    overrides = tmp_path / "category-overrides.json"
    monkeypatch.setattr(reports, "OVERRIDES", overrides)
    monkeypatch.setattr(reports, "ROOT", tmp_path)  # 마지막 안내 출력이 상대경로를 만든다
    monkeypatch.setattr(reports, "query", lambda sql, local: (
        [{"id": 4, "rid": "dkj:15420:_", "status": "new"}] if sql.lstrip().startswith("SELECT") else []
    ))
    monkeypatch.setattr(reports, "product_index",
                        lambda: {"dkj:15420:_": {"shop": "dkj", "source_product_id": "15420"}})

    reports.cmd_accept(Namespace(id="4", category="non_halal", local=True))
    reports.cmd_accept(Namespace(id="4", category="meat", local=True))

    entry = json.loads(overrides.read_text(encoding="utf-8"))["overrides"]["dkj"]["15420"]
    assert entry["halal"] == "non_halal", "나중 승인이 앞의 것을 지우면 상품이 다시 노출된다"
    assert entry["category"] == "meat"


def test_operator_commands_read_production_by_default():
    """기본이 로컬이면 운영 신고가 조용히 0건으로 보인다.

    실제로 5건이 하루 넘게 묻혔다. 운영 명령이 느린 것보다 틀린 답을
    조용히 내는 것이 나쁘다.
    """
    assert 'parser.add_argument("--local", action="store_true", default=False,' in REPORTS
    assert 'default=True' not in REPORTS.split("def main()")[1], "--local 이 다시 기본이 되면 안 된다"


def test_operator_commands_say_which_database_they_read():
    """기본값만 뒤집으면 부족하다. --local 을 붙인 것을 잊고 0건을 믿게 된다."""
    assert "'로컬' if args.local else '운영'" in REPORTS
    tail = REPORTS[REPORTS.index("args = parser.parse_args()"):]
    assert tail.index("print(") < tail.index("return args.func"), "실행 전에 찍어야 한다"


# --- resolve: override 없이 닫는 경로 ----------------------------------------

class FakeD1:
    """작은 가짜 D1.

    SQL 문자열만 검사하는 테스트로는 `AND status = 'new'` 가 빠진 것을 못 잡는다.
    조건을 실제로 지키는 저장소를 흉내 내야 그 변형이 빨간불이 된다.
    """

    SET = re.compile(r"(\w+) = (?:'([^']*)'|CAST\(x'([0-9a-f]*)' AS TEXT\))")

    def __init__(self, *rows):
        self.rows = {row["id"]: dict(row) for row in rows}

    def __call__(self, sql, local):
        sql = sql.strip()
        if sql.startswith("SELECT"):
            by_status = re.search(r"WHERE status = '(\w+)'", sql)
            if by_status:
                return [dict(row) for row in self.rows.values()
                        if row["status"] == by_status.group(1)]
            found = self.rows.get(int(re.search(r"id = (\d+)", sql).group(1)))
            return [dict(found)] if found else []

        assert sql.startswith("UPDATE reports SET"), sql
        row = self.rows.get(int(re.search(r"WHERE id = (\d+)", sql).group(1)))
        guard = re.search(r"AND status = '(\w+)'", sql)
        if row is None or (guard and row["status"] != guard.group(1)):
            return []
        for field, quoted, encoded in self.SET.findall(sql.split(" WHERE ")[0]):
            row[field] = bytes.fromhex(encoded).decode("utf-8") if encoded else quoted
        return [{"id": row["id"]}]


def _resolve_setup(monkeypatch, tmp_path, *rows, products=None):
    """resolve 를 실제로 돌릴 준비. overrides 파일은 손대지 않는 것이 계약이다."""
    from argparse import Namespace

    reports = _reports_module()
    overrides = tmp_path / "category-overrides.json"
    overrides.write_text('{"schema_version": 1, "overrides": {"dkj": {"15420": {}}}}',
                         encoding="utf-8")
    db = FakeD1(*rows)
    monkeypatch.setattr(reports, "OVERRIDES", overrides)
    monkeypatch.setattr(reports, "query", db)
    monkeypatch.setattr(reports, "product_index", lambda: products or {})
    return reports, db, overrides, Namespace


NEW_REPORT = {"id": 7, "rid": "dkj:15420:_", "status": "new",
              "issue_type": "photo", "resolution_note": None, "status_changed_at": None}


def test_resolve_closes_a_new_report_with_its_reason(tmp_path, monkeypatch):
    reports, db, overrides, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT)
    before = overrides.read_bytes()

    assert reports.cmd_resolve(Namespace(id="7", reason="사진 보충으로 해결됨", local=True)) == 0

    row = db.rows[7]
    assert row["status"] == "resolved"
    assert row["resolution_note"] == "사진 보충으로 해결됨"
    assert row["status_changed_at"], "언제 닫았는지 남지 않으면 나중에 되짚을 수 없다"
    assert overrides.read_bytes() == before, "resolve 는 override 를 만들지 않는다"


def test_resolve_works_when_the_product_is_gone(tmp_path, monkeypatch):
    """이 명령을 만든 이유다. 사라진 상품의 신고를 닫을 수 없으면 쓸모가 없다."""
    reports, db, _, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT, products={})
    assert reports.cmd_resolve(Namespace(id="7", reason="매장에서 사라짐", local=True)) == 0
    assert db.rows[7]["status"] == "resolved"


def test_resolve_works_when_the_product_still_exists(tmp_path, monkeypatch):
    reports, db, _, Namespace = _resolve_setup(
        monkeypatch, tmp_path, NEW_REPORT,
        products={"dkj:15420:_": {"shop": "dkj", "source_product_id": "15420", "name": "항정살"}})
    assert reports.cmd_resolve(Namespace(id="7", reason="이미 반영됨", local=True)) == 0
    assert db.rows[7]["status"] == "resolved"


def test_resolve_refuses_an_unknown_report(tmp_path, monkeypatch):
    reports, _, _, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT)
    # 어떤 가드가 막았는지까지 본다. "무언가 막았다" 로는 앞의 검사를 지워도
    # 뒤의 UPDATE 조건이 대신 막아 테스트가 통과한다.
    with pytest.raises(SystemExit, match="가 없다"):
        reports.cmd_resolve(Namespace(id="999", reason="없는 신고", local=True))


@pytest.mark.parametrize("status", ["resolved", "accepted_pending_apply", "applied"])
def test_resolve_refuses_anything_that_is_not_new(tmp_path, monkeypatch, status):
    """재실행이 사유를 덮어쓰면 언제 왜 닫혔는지가 사라진다."""
    reports, db, _, Namespace = _resolve_setup(
        monkeypatch, tmp_path, dict(NEW_REPORT, status=status, resolution_note="처음 사유"))
    with pytest.raises(SystemExit, match=f"이미 {status}"):
        reports.cmd_resolve(Namespace(id="7", reason="두 번째 사유", local=True))
    assert db.rows[7]["status"] == status
    assert db.rows[7]["resolution_note"] == "처음 사유"


@pytest.mark.parametrize("reason", ["", "   ", "\n\t "])
def test_resolve_requires_a_real_reason(tmp_path, monkeypatch, reason):
    reports, db, _, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT)
    with pytest.raises(SystemExit):
        reports.cmd_resolve(Namespace(id="7", reason=reason, local=True))
    assert db.rows[7]["status"] == "new"


def test_resolve_refuses_an_overlong_reason(tmp_path, monkeypatch):
    reports, db, _, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT)
    with pytest.raises(SystemExit):
        reports.cmd_resolve(Namespace(id="7", reason="가" * 301, local=True))
    assert db.rows[7]["status"] == "new"


@pytest.mark.parametrize("reason", [
    "사진이 'None' 으로 들어와 있었다",
    "사진 자동 보충으로 해결됨 ✅ (2026-08-25)",
])
def test_resolve_stores_awkward_reasons_intact(tmp_path, monkeypatch, reason):
    """따옴표·한글·이모지가 손실되거나 구문을 깨뜨리면 안 된다."""
    reports, db, _, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT)
    assert reports.cmd_resolve(Namespace(id="7", reason=reason, local=True)) == 0
    assert db.rows[7]["resolution_note"] == reason


def test_resolve_does_not_let_a_reason_touch_other_rows(tmp_path, monkeypatch):
    reports, db, _, Namespace = _resolve_setup(
        monkeypatch, tmp_path, NEW_REPORT, dict(NEW_REPORT, id=8))
    attack = "x'; UPDATE reports SET status = 'applied'; --"

    assert reports.cmd_resolve(Namespace(id="7", reason=attack, local=True)) == 0
    assert db.rows[7]["resolution_note"] == attack
    assert db.rows[8]["status"] == "new", "다른 신고가 함께 바뀌면 안 된다"


def test_resolve_stops_when_someone_else_got_there_first(tmp_path, monkeypatch):
    """조회와 갱신 사이에 상태가 바뀌면 조용히 덮어쓰지 않고 멈춘다."""
    reports, db, _, Namespace = _resolve_setup(monkeypatch, tmp_path, NEW_REPORT)
    real = db.__call__

    def racing(sql, local):
        if sql.lstrip().startswith("SELECT"):
            found = real(sql, local)
            db.rows[7]["status"] = "accepted_pending_apply"
            return found
        return real(sql, local)

    monkeypatch.setattr(reports, "query", racing)
    with pytest.raises(SystemExit, match="그 사이 바뀌었다"):
        reports.cmd_resolve(Namespace(id="7", reason="사진 보충", local=True))
    assert db.rows[7]["status"] == "accepted_pending_apply"


def test_listing_resolved_reports_shows_why_they_were_closed(tmp_path, monkeypatch, capsys):
    """사유를 저장만 하고 보여주지 않으면 나중에 되짚을 수 없다."""
    reports, _, _, Namespace = _resolve_setup(
        monkeypatch, tmp_path,
        dict(NEW_REPORT, status="resolved", resolution_note="사진 보충으로 해결됨"))

    assert reports.cmd_list(Namespace(status="resolved", limit=50, local=True)) == 0
    assert "사진 보충으로 해결됨" in capsys.readouterr().out
