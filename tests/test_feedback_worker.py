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
    assert "outcome.success === true" in SOURCE


def test_non_halal_is_not_exposed_in_the_form_yet():
    """처리·저장·긴급 알림 계약이 없다. 열면 접수만 되고 처리가 안 된다."""
    types = SOURCE[SOURCE.index("const ISSUE_TYPES"):]
    types = types[:types.index("]);")]
    assert "non_halal" not in types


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
    assert 'bucket[product["source_product_id"]]' in REPORTS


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

def test_extra_origin_is_not_in_the_deployed_config():
    """EXTRA_ORIGIN 은 .dev.vars 에만 있어야 한다. 배포 설정에 있으면 안 된다."""
    raw = (ROOT / "worker-feedback/wrangler.jsonc").read_text(encoding="utf-8")
    assert "EXTRA_ORIGIN" not in raw
    config = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    assert "EXTRA_ORIGIN" not in json.dumps(config.get("vars", {}))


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
