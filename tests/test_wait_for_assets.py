"""배포 직후 정적 파일 대기 스크립트(scripts/wait-for-assets.mjs) 검사.

스모크 전에 새 JS 조각이 실제 주소에서 열릴 때까지 기다리는지, 끝까지 안 열려도
판정은 스모크에 맡기고 성공(0)으로 끝나는지 본다.
"""
from __future__ import annotations

import functools
import http.server
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wait-for-assets.mjs"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node 필요")


def _serve(directory: Path):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    handler.log_message = lambda *args: None  # type: ignore[assignment]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _run(base_url: str, client_dir: Path, timeout_s: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", str(SCRIPT), base_url, str(client_dir), str(timeout_s)],
        capture_output=True, text=True, timeout=60, check=False,
    )


def test_waits_until_late_asset_appears(tmp_path: Path) -> None:
    client = tmp_path / "client"
    served = tmp_path / "served"
    (client / "_next/static/chunks").mkdir(parents=True)
    (served / "_next/static/chunks").mkdir(parents=True)
    for name in ("a.js", "late.js"):
        (client / "_next/static/chunks" / name).write_text("x")
    (served / "_next/static/chunks/a.js").write_text("x")
    server = _serve(served)
    try:
        # 늦게 퍼지는 파일을 흉내 낸다: 4초 뒤에 생긴다.
        timer = threading.Timer(4, lambda: (served / "_next/static/chunks/late.js").write_text("x"))
        timer.start()
        result = _run(f"http://127.0.0.1:{server.server_address[1]}", client, 30)
        timer.join()
    finally:
        server.shutdown()
    assert result.returncode == 0
    assert "새 정적 파일 2개" in result.stdout
    assert "아직 열리지 않는 정적 파일 1개" in result.stdout
    assert "모두 열립니다" in result.stdout


def test_gives_up_without_failing(tmp_path: Path) -> None:
    client = tmp_path / "client"
    (client / "_next/static/chunks").mkdir(parents=True)
    (client / "_next/static/chunks/missing.js").write_text("x")
    served = tmp_path / "served"
    served.mkdir()
    server = _serve(served)
    try:
        result = _run(f"http://127.0.0.1:{server.server_address[1]}", client, 2)
    finally:
        server.shutdown()
    assert result.returncode == 0
    assert "::warning::" in result.stdout
    assert "/_next/static/chunks/missing.js" in result.stdout


def test_requires_base_url() -> None:
    result = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 2
