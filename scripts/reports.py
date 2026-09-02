#!/usr/bin/env python3
"""신고 조회·승인 운영 명령.

  reports.py list [--status new] [--limit 50]
  reports.py non-halal                     긴급 경로. 최소 매일 확인한다
  reports.py patterns [--min 3]            반복되는 오류를 규칙 후보로
  reports.py accept <id> <category>        rid 재조회 → override 기록
  reports.py mark-applied                  배포가 끝난 뒤에만
  reports.py resolve <id> --reason "..."   적용할 변경 없이 닫는다

상태는 new → accepted_pending_apply → applied 다. override 가 main 에 병합되고
실제로 배포된 뒤에만 applied 로 바꾼다. 승인 직후 PR 이나 배포가 실패할 수 있다.

override 가 필요 없는 종료는 new → resolved 로 따로 간다. 사진을 다른 작업에서
이미 채웠거나, 상품이 매장에서 사라져 더 적용할 것이 없는 경우다. `resolved` 는
"신고가 틀렸다" 가 아니라 "더 적용할 변경이 없다" 는 뜻이다.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper import atomic_json  # noqa: E402
from scraper.classified import CLASSIFIER_VERSION  # noqa: E402

DB_NAME = "korea-in-uae-feedback"
OVERRIDES = ROOT / "data/category-overrides.json"
WRANGLER = ROOT / "node_modules/.bin/wrangler"
CATEGORIES = ROOT / "config/category_rules.json"
NON_HALAL = "non_halal"
MAX_REASON = 300


def sql_text(value: str) -> str:
    """값을 SQL 구문에서 떼어 놓는다.

    wrangler d1 execute 는 --command 로 문자열 하나만 받아 바인딩 자리가 없다.
    따옴표를 이스케이프하는 대신 UTF-8 바이트를 hex literal 로 넘긴다. 작은따옴표
    · 한글 · 이모지 · SQL 처럼 보이는 문자열이 섞여도 구문에 닿지 않는다.
    """
    return f"CAST(x'{value.encode('utf-8').hex()}' AS TEXT)"


def query(sql: str, local: bool) -> List[Dict[str, Any]]:
    """D1 조회. 로컬과 원격을 같은 코드로 다룬다."""
    # -c 를 명시한다. 루트의 .wrangler/deploy/config.json 과 충돌하면
    # wrangler 가 어느 설정을 쓸지 몰라 멈춘다.
    command = [str(WRANGLER), "d1", "execute", DB_NAME, "-c", "wrangler.jsonc",
               "--local" if local else "--remote", "--json", "--command", sql]
    proc = subprocess.run(command, cwd=ROOT / "worker-feedback",
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"D1 조회 실패:\n{proc.stderr}")
    payload = json.loads(proc.stdout)
    return payload[0].get("results", []) if payload else []


def product_index() -> Dict[str, Dict[str, str]]:
    """rid → shop·source_product_id. 문자열을 쪼개지 않고 현재 데이터로 만든다.

    상품 ID 에 구분자가 섞여 있으면 rid 를 잘라내는 방식은 깨진다.
    인덱서와 같은 규칙으로 rid 를 만들어 정확히 대조한다.
    """
    index: Dict[str, Dict[str, str]] = {}
    for path in sorted((ROOT / "data/shops").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        shop = payload.get("meta", {}).get("shop") or path.stem
        for product in payload.get("products", []):
            spid = str(product["source_product_id"])
            variant = product.get("source_variant_id") or "_"
            index[f"{shop}:{spid}:{variant}"] = {
                "shop": shop,
                "source_product_id": spid,
                "name": product.get("name_clean") or product.get("name_raw") or "",
            }
    return index


def valid_categories() -> set:
    payload = json.loads(CATEGORIES.read_text(encoding="utf-8"))
    return {entry["id"] for entry in payload["categories"]}


def show(rows: List[Dict[str, Any]], index: Dict[str, Dict[str, str]]) -> None:
    if not rows:
        print("  없음")
        return
    for row in rows:
        product = index.get(row["rid"])
        name = product["name"][:40] if product else "(현재 데이터에 없음)"
        print(f"  #{row['id']:<5} {row['status']:22} {row['issue_type']:16} {name}")
        print(f"        rid={row['rid']}")
        if row.get("suggested_category"):
            print(f"        제안: {row['suggested_category']}")
        if row.get("resolution_note"):
            print(f"        종료: {row['resolution_note'][:160]!r}")
        if row.get("comment"):
            # 자유 입력은 텍스트로만 다룬다. 링크로 만들지 않는다.
            print(f"        설명: {row['comment'][:160]!r}")


def cmd_list(args: argparse.Namespace) -> int:
    rows = query(
        f"SELECT * FROM reports WHERE status = '{args.status}' "
        f"ORDER BY created_at DESC LIMIT {int(args.limit)}", args.local)
    print(f"== {args.status} {len(rows)}건")
    show(rows, product_index())
    return 0


def cmd_non_halal(args: argparse.Namespace) -> int:
    """논할랄은 category override 로 처리할 수 없다. 별도 큐로 본다."""
    rows = query(
        "SELECT * FROM reports WHERE issue_type = 'non_halal' "
        "AND status IN ('new','accepted_pending_apply') ORDER BY created_at", args.local)
    print(f"== 논할랄 신고 {len(rows)}건  (최소 매일 확인)")
    show(rows, product_index())
    if rows:
        print("\n  ⚠ 이 경로는 아직 자동 처리가 없다. 상품 정보를 자동으로 바꾸지 않는다.")
    return 0


def cmd_patterns(args: argparse.Namespace) -> int:
    """한 건으로 규칙을 바꾸지 않는다. 반복될 때만 후보로 올린다."""
    rows = query(
        "SELECT json_extract(as_submitted,'$.current_category') AS was, "
        "suggested_category AS should, COUNT(*) AS n FROM reports "
        "WHERE suggested_category IS NOT NULL GROUP BY was, should "
        f"HAVING n >= {int(args.min)} ORDER BY n DESC", args.local)
    print(f"== 규칙 변경 후보 ({args.min}건 이상 반복)")
    for row in rows:
        print(f"  {row['n']:4}  {row['was']} → {row['should']}")
    if not rows:
        print("  없음")
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    # non_halal 은 카테고리가 아니라 속성이다. 같은 항목의 다른 열에 들어간다.
    allowed = valid_categories()
    if args.category != NON_HALAL and args.category not in allowed:
        raise SystemExit(f"없는 카테고리: {args.category}")

    rows = query(f"SELECT * FROM reports WHERE id = {int(args.id)}", args.local)
    if not rows:
        raise SystemExit(f"신고 #{args.id} 가 없다")
    report = rows[0]
    if report["status"] != "new":
        raise SystemExit(f"#{args.id} 는 이미 {report['status']} 다")

    # 브라우저가 보낸 shop·category 를 믿지 않는다. 지금 데이터에서 다시 찾는다.
    product = product_index().get(report["rid"])
    if product is None:
        raise SystemExit(
            f"rid={report['rid']} 가 현재 상품 데이터에 없다. 승인하지 않는다.")

    payload, token = (json.loads(OVERRIDES.read_text(encoding="utf-8")), atomic_json.fingerprint(OVERRIDES)) \
        if OVERRIDES.exists() else ({"schema_version": 1, "overrides": {}}, "")
    payload.setdefault("overrides", {})
    bucket = payload["overrides"].setdefault(product["shop"], {})
    # 덮어쓰지 않고 합친다. 한 상품이 카테고리와 논할랄 승인을 함께 가질 수 있다.
    entry = bucket.setdefault(product["source_product_id"], {})
    entry.update({
        "halal": NON_HALAL} if args.category == NON_HALAL else {"category": args.category})
    entry.update({
        "report_id": int(args.id),
        "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "classifier_version": CLASSIFIER_VERSION,
    })
    atomic_json.save_json(OVERRIDES, payload, token or None)

    query(f"UPDATE reports SET status = 'accepted_pending_apply', "
          f"status_changed_at = '{datetime.now(timezone.utc).isoformat(timespec='seconds')}' "
          f"WHERE id = {int(args.id)}", args.local)
    print(f"#{args.id} → accepted_pending_apply")
    print(f"  {product['shop']}:{product['source_product_id']} → {args.category}")
    print(f"  {OVERRIDES.relative_to(ROOT)} 를 커밋·병합·배포한 뒤 mark-applied 를 실행해라.")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    """override 없이 닫는다. 사진 보충·상품 삭제처럼 적용할 변경이 없을 때다."""
    reason = (args.reason or "").strip()
    if not reason:
        raise SystemExit("--reason 이 비어 있다. 왜 닫는지 남겨라")
    if len(reason) > MAX_REASON:
        raise SystemExit(f"--reason 이 너무 길다: {len(reason)}자 > {MAX_REASON}")

    rows = query(f"SELECT * FROM reports WHERE id = {int(args.id)}", args.local)
    if not rows:
        raise SystemExit(f"신고 #{args.id} 가 없다")
    status = rows[0]["status"]
    if status != "new":
        raise SystemExit(f"#{args.id} 는 이미 {status} 다")

    # 사라진 상품의 신고를 닫으려고 만든 명령이다. accept 와 달리
    # product_index() 로 존재를 요구하면 정작 필요한 경우를 막는다.
    # 조회와 갱신 사이에 다른 운영자가 먼저 처리했을 수 있다. WHERE 에
    # status='new' 를 남기고 RETURNING 으로 한 건이 실제로 바뀐 것을 확인한다.
    changed = query(
        f"UPDATE reports SET status = 'resolved', "
        f"status_changed_at = {sql_text(datetime.now(timezone.utc).isoformat(timespec='seconds'))}, "
        f"resolution_note = {sql_text(reason)} "
        f"WHERE id = {int(args.id)} AND status = 'new' RETURNING id", args.local)
    if not changed:
        raise SystemExit(f"#{args.id} 의 상태가 그 사이 바뀌었다. 다시 확인해라")

    print(f"#{args.id} → resolved")
    print(f"  사유: {reason}")
    return 0


def cmd_mark_applied(args: argparse.Namespace) -> int:
    """override 가 실제로 배포된 뒤에만 부른다. 재실행해도 중복되지 않는다."""
    if not OVERRIDES.exists():
        raise SystemExit("overrides 파일이 없다")
    payload = json.loads(OVERRIDES.read_text(encoding="utf-8"))
    ids = sorted({
        entry["report_id"]
        for bucket in payload.get("overrides", {}).values()
        for entry in bucket.values()
        if entry.get("report_id")
    })
    if not ids:
        print("적용 대기 중인 신고가 없다")
        return 0
    joined = ",".join(str(i) for i in ids)
    query(f"UPDATE reports SET status = 'applied', "
          f"status_changed_at = '{datetime.now(timezone.utc).isoformat(timespec='seconds')}' "
          f"WHERE id IN ({joined}) AND status = 'accepted_pending_apply'", args.local)
    print(f"applied 로 표시: {joined}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    # 기본을 원격으로 둔다. 기본이 로컬이면 프로덕션에 신고가 쌓여 있어도
    # `list` 가 조용히 `0건` 을 보여준다. 실제로 5건을 하루 넘게 못 봤다.
    # 운영 명령이 틀린 답을 조용히 내는 것보다 느린 편이 낫다.
    parser.add_argument("--local", action="store_true", default=False,
                        help="로컬 D1. 기본은 운영 D1 이다")
    parser.add_argument("--remote", dest="local", action="store_false",
                        help="운영 D1 (기본). 명시해도 된다")
    sub = parser.add_subparsers(dest="command", required=True)

    listing = sub.add_parser("list")
    listing.add_argument("--status", default="new")
    listing.add_argument("--limit", type=int, default=50)
    listing.set_defaults(func=cmd_list)

    sub.add_parser("non-halal").set_defaults(func=cmd_non_halal)

    patterns = sub.add_parser("patterns")
    patterns.add_argument("--min", type=int, default=3)
    patterns.set_defaults(func=cmd_patterns)

    accept = sub.add_parser("accept")
    accept.add_argument("id")
    accept.add_argument("category")
    accept.set_defaults(func=cmd_accept)

    resolve = sub.add_parser("resolve")
    resolve.add_argument("id")
    resolve.add_argument("--reason", required=True)
    resolve.set_defaults(func=cmd_resolve)

    sub.add_parser("mark-applied").set_defaults(func=cmd_mark_applied)

    args = parser.parse_args()
    # 어느 DB 를 본 결과인지 화면에 남긴다. 기본값을 뒤집는 것만으로는
    # 부족하다. `--local` 을 붙인 것을 잊고 0건을 믿는 일이 다시 생긴다.
    print(f"[{'로컬' if args.local else '운영'} D1] {DB_NAME}", file=sys.stderr)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
