"""가드가 실제로 테스트에 걸리는지 확인한다.

테스트가 초록불이라고 해서 방어가 동작한다는 뜻은 아니다. 아무것도 검증하지
않는 테스트도 초록불이다. 여기서는 **가드를 하나씩 부러뜨려 보고 그때마다
테스트가 빨간불이 되는지** 본다. 안 되면 그 가드는 지켜지지 않고 있다.

실제로 이 방식으로 두 번 구멍을 찾았다.

- 가짜 세션이 `allow_redirects` 를 무시해, `True` 로 바꿔도 24개가 전부 통과했다
- `Retry(redirect=False)` 를 지우면 기본값 `None` 이 되는데 `not retry.redirect` 가
  `None` 에도 참이라 통과했다

## 작업 파일을 건드리지 않는다

저장소를 임시 디렉터리에 복사하고 거기서 변형한다. `try/finally` 는 보통
예외에는 안전하지만 `SIGKILL`·전원 차단에는 실행되지 않아 변형된 코드가
남는다. 원본은 읽기만 한다.

## "잡혔다" 의 정의

pytest 종료 코드 **1** 만 인정한다. 2~5 는 수집 실패·문법 오류·테스트 없음이라
가드가 잡은 증거가 아니다. 변형이 `SyntaxError` 를 내면 pytest 는 2로 끝나는데,
종료 코드를 안 보고 "통과가 아니니 잡혔다" 로 세면 아무 가드도 검증하지 않은
채 초록불이 된다.

실행:
    .venv/bin/python scripts/mutation_check.py
    .venv/bin/python scripts/mutation_check.py --only "리다이렉트"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = ROOT / "tests" / "mutations.json"

# 복사에서 뺀다. public/images 는 87MB / 4,840장이라 뮤테이션마다 복사하면 감당이 안 된다.
EXCLUDE = shutil.ignore_patterns(
    ".git", ".venv", "node_modules", "public/images", "images",
    "dist", ".next", ".vinext", ".wrangler", "__pycache__", ".pytest_cache",
    "playwright-report", "test-results", "*.webp",
)

PASSED, FAILED = 0, 1  # pytest 종료 코드


def run_pytest(workdir: Path, tests: str) -> int:
    """임시 사본에서 테스트를 돌린다.

    `cwd` 와 `PYTHONPATH` 를 임시 저장소로 고정한다. 이게 없으면 pytest 가
    원본 모듈을 불러와 **모든 검증이 가짜**가 된다. 전부 "잡혔다" 고 나오는데
    실제로는 아무것도 변형되지 않은 상태다.
    """
    return subprocess.run(
        [sys.executable, "-m", "pytest", tests, "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=workdir,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(workdir), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
    ).returncode


def verify_temp_copy_is_used(workdir: Path, module: str) -> None:
    """임시 사본을 정말 import 하는지 확인한다. 이 확인이 없으면 전부 무의미하다."""
    result = subprocess.run(
        [sys.executable, "-c", f"import {module} as m; print(m.__file__)"],
        cwd=workdir,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(workdir)},
        capture_output=True,
        text=True,
    )
    # macOS 는 /var 가 /private/var 심볼릭 링크라 문자열 비교로는 어긋난다.
    loaded = Path(result.stdout.strip() or "/nonexistent").resolve()
    if not loaded.is_relative_to(workdir.resolve()):
        raise SystemExit(f"임시 사본이 아니라 {loaded} 를 불러왔다. 검증이 무의미하다.")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Check that guards are actually tested")
    parser.add_argument("--only", default="", help="라벨에 이 문자열이 든 것만 실행")
    args = parser.parse_args()

    mutations: List[Dict[str, Any]] = json.loads(MUTATIONS.read_text(encoding="utf-8"))
    if args.only:
        mutations = [m for m in mutations if args.only in m["label"]]
    if not mutations:
        print("실행할 뮤테이션이 없다.")
        return 1

    before = {m["file"]: digest(ROOT / m["file"]) for m in mutations}

    with tempfile.TemporaryDirectory(prefix="mutation-") as temp:
        workdir = Path(temp) / "repo"
        shutil.copytree(ROOT, workdir, ignore=EXCLUDE, symlinks=True)
        verify_temp_copy_is_used(workdir, "scraper.image_manifest")

        # 변형 전에 원본 상태가 초록인지 본다. 원래 빨간 테스트를 "잡았다" 로 셀 수 없다.
        baselines = {}
        for tests in sorted({m["tests"] for m in mutations}):
            code = run_pytest(workdir, tests)
            baselines[tests] = code
            if code != PASSED:
                print(f"기준 상태부터 실패한다: {tests} (종료 코드 {code})")
                return 1

        results = []
        for mutation in mutations:
            target = workdir / mutation["file"]
            original = target.read_text(encoding="utf-8")

            occurrences = original.count(mutation["find"])
            if occurrences != 1:
                results.append((mutation["label"], "낡음", f"find 가 {occurrences}번 나온다"))
                continue

            target.write_text(original.replace(mutation["find"], mutation["replace"], 1), encoding="utf-8")
            code = run_pytest(workdir, mutation["tests"])
            target.write_text(original, encoding="utf-8")

            if code == FAILED:
                results.append((mutation["label"], "잡힘", ""))
            elif code == PASSED:
                results.append((mutation["label"], "★ 안 잡힘", "가드가 테스트로 지켜지지 않는다"))
            else:
                results.append((mutation["label"], "★ 무효", f"pytest 종료 코드 {code}"))

    width = max(len(label) for label, _, _ in results)
    for label, verdict, note in results:
        print(f"{label:<{width}}  {verdict}{'  ' + note if note else ''}")

    for path, expected in before.items():
        if digest(ROOT / path) != expected:
            print(f"\n원본이 바뀌었다: {path}")
            return 1

    bad = [r for r in results if r[1] != "잡힘"]
    print("─" * (width + 12))
    print(f"{len(results) - len(bad)} / {len(results)} 잡힘")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
