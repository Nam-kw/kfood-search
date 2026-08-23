"""JSON 파일을 원자적으로 저장한다. 오래된 쓰기가 최신 기록을 덮지 못하게 한다.

`scraper.image_manifest` 가 쓰던 방식을 그대로 옮긴 것이다. 카테고리 쪽에서도
같은 보장이 필요한데, 이미지 도메인 모듈에 의존하게 만들 수는 없다.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any, Optional


class ConcurrentUpdate(RuntimeError):
    """읽은 뒤 남이 먼저 저장했다. 덮어쓰지 않고 멈춘다.

    **다시 저장하지 마라.** 같은 메모리 상태를 재시도로 밀어 넣으면 이 검사가
    막은 것을 그대로 되돌린다. 최신 파일을 다시 읽고 다시 판단해야 한다.
    """


def fingerprint(path: Path) -> str:
    """파일 내용의 지문. 없으면 빈 문자열."""
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path: Path, payload: Any, expected: Optional[str] = None) -> str:
    """저장하고 **새 지문**을 돌려준다.

    임시 파일에 완성한 뒤 원자적으로 교체한다.

    **`replace()` 만으로는 부족하다.** 그것은 반쯤 저장되는 것을 막을 뿐,
    오래된 쓰기가 최신 기록을 덮는 것은 막지 못한다.

        A: 로드
        B: 수정·저장
        A: 오래된 상태 저장     → B 의 기록 소실

    그래서 `expected` 지문을 받아 **교체 직전에 다시 확인**한다. 확인과 교체를
    같은 잠금 안에서 하므로 그 사이에 창이 없다.

    새 지문을 돌려주는 이유: 같은 프로세스가 두 번째로 저장할 때 옛 지문을
    들고 있으면 스스로 막힌다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    # 임시 파일은 대상과 같은 디렉터리에 둔다. 다른 파일시스템이면 os.replace
    # 의 원자성이 깨진다. 이름에 pid 를 넣어 동시 저장이 서로의 임시 파일에
    # 섞여 쓰지 않게 한다.
    temp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    lock_path = path.with_name(f"{path.name}.lock")
    try:
        with temp.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")

        with lock_path.open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                if expected is not None and fingerprint(path) != expected:
                    raise ConcurrentUpdate(
                        f"{path.name} 이 읽은 뒤 바뀌었다. 다시 읽고 다시 판단하라."
                    )
                os.replace(temp, path)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    finally:
        temp.unlink(missing_ok=True)

    return fingerprint(path)
