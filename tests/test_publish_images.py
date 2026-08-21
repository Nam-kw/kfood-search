"""업로더의 확인 방식과 중복 제거 계약을 고정한다.

예전 `head()` 는 이름만 HEAD 이고 실제로는 객체를 통째로 다시 내려받았다.
업로드 1건마다 wrangler 가 두 번 뜨고 asaks 590장이 43분 걸렸다.

여기서 지키는 것은 셋이다.

    확인은 GET 이 아니라 HEAD 다
    200 · image/webp · 크기 0 초과 만 성공이다
    같은 객체를 한 실행에서 두 번 올리지 않는다
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "publish_images", ROOT / "scripts" / "publish_images.py"
)
publish_images = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish_images)

KEY = "images/asaks/" + "a" * 64 + ".webp"
OTHER = "images/asaks/" + "b" * 64 + ".webp"


class FakeResponse:
    def __init__(self, status: int, headers: dict) -> None:
        self.status_code = status
        self.headers = headers
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeSession:
    """`requests.Session` 중 우리가 쓰는 것만 흉내낸다.

    목킹 라이브러리를 쓰지 않는 이 저장소 방식(tests/test_shopify.py)을 따른다.
    """

    def __init__(self, response=None, error=None) -> None:
        self.response = response
        self.error = error
        self.head_calls: list[tuple] = []
        self.get_calls: list[str] = []

    def head(self, url, **kwargs):
        self.head_calls.append((url, kwargs))
        if self.error is not None:
            raise self.error
        return self.response

    def get(self, url, **kwargs):  # 불리면 안 된다
        self.get_calls.append(url)
        raise AssertionError("확인에 GET 을 쓰면 안 된다")


def ok_headers(length: str = "1234", content_type: str = "image/webp") -> dict:
    return {"Content-Type": content_type, "Content-Length": length}


def store(session, **kwargs):
    """진짜 `WranglerStore`. 바꾸는 것은 wrangler 프로세스 호출뿐이다.

    `put()` 을 통째로 덮어쓰면 실제 코드의 중복 방어를 검사하지 못한다.
    그래서 `_run()` 만 가짜로 두고 나머지는 그대로 돌린다.
    """
    made = publish_images.WranglerStore(session=session, **kwargs)
    made.wrangler_calls: list[tuple] = []

    def fake_run(*args):
        made.wrangler_calls.append(args)
        return SimpleNamespace(returncode=0, stderr="")

    made._run = fake_run
    return made


def put_keys(made) -> list:
    """wrangler 에 실제로 나간 업로드 호출의 대상 키."""
    return [
        call[3].split("/", 1)[1]
        for call in made.wrangler_calls
        if call[:3] == ("r2", "object", "put")
    ]


def test_verification_uses_head_not_get() -> None:
    session = FakeSession(FakeResponse(200, ok_headers()))
    assert store(session).head(KEY) is True
    assert len(session.head_calls) == 1
    assert session.get_calls == []

    url, kwargs = session.head_calls[0]
    assert url == f"{publish_images.IMAGE_BASE_URL}/{KEY}"
    # 3xx 는 그 주소에 객체가 있다는 뜻이 아니다.
    assert kwargs["allow_redirects"] is False
    # 확인 하나에 매달려 전체 실행이 서면 안 된다.
    assert kwargs["timeout"] == publish_images.HEAD_TIMEOUT


@pytest.mark.parametrize(
    "status, headers",
    [
        (404, ok_headers()),
        (500, ok_headers()),
        (301, ok_headers()),          # 리다이렉트는 성공이 아니다
        (200, ok_headers(length="0")),  # 빈 객체 방지
        (200, ok_headers(content_type="text/html")),
        (200, {"Content-Type": "image/webp"}),  # Content-Length 없음
    ],
)
def test_only_a_real_webp_body_counts_as_success(status, headers) -> None:
    made = store(FakeSession(FakeResponse(status, headers)))
    assert made.head(KEY) is False
    # 실패한 키를 캐시하면 재실행이 영영 고치지 못한다.
    assert made.verified_keys == set()


def test_network_failure_is_not_success() -> None:
    made = store(FakeSession(error=requests.ConnectionError("timeout")))
    assert made.head(KEY) is False
    assert made.verified_keys == set()


def test_content_type_parameters_and_case_are_ignored() -> None:
    session = FakeSession(FakeResponse(200, ok_headers(content_type="IMAGE/WebP; charset=binary")))
    assert store(session).head(KEY) is True


def test_a_shared_object_is_uploaded_and_checked_once() -> None:
    """같은 사진을 여러 상품이 공유한다. asaks 는 590 rid 가 571 객체였다.

    진짜 `put()` 을 부른다. wrangler 로 나간 업로드가 한 번인지 본다.
    """
    session = FakeSession(FakeResponse(200, ok_headers()))
    made = store(session)

    for _ in range(3):           # 같은 object_key 를 세 rid 가 가리키는 상황
        made.put(KEY, b"body")
        assert made.head(KEY) is True

    assert put_keys(made) == [KEY], "같은 객체를 wrangler 로 다시 올리면 안 된다"
    assert made.put_count == 1
    assert len(session.head_calls) == 1, "확인도 한 번이면 충분하다"


def test_a_failed_key_is_retried_on_the_next_pass() -> None:
    session = FakeSession(FakeResponse(500, ok_headers()))
    made = store(session)

    made.put(KEY, b"body")
    assert made.head(KEY) is False

    # 서버가 정상으로 돌아온 뒤 같은 실행에서 다시 시도한다.
    session.response = FakeResponse(200, ok_headers())
    made.put(KEY, b"body")
    assert made.head(KEY) is True

    assert put_keys(made) == [KEY, KEY], "실패한 키는 다시 올려야 한다"
    assert len(session.head_calls) == 2, "실패 1회 + 성공 1회"
    assert made.verified_keys == {KEY}, "성공한 뒤에야 캐시된다"


def test_distinct_keys_are_each_checked() -> None:
    session = FakeSession(FakeResponse(200, ok_headers()))
    made = store(session)
    assert made.head(KEY) is True
    assert made.head(OTHER) is True
    assert made.verified_keys == {KEY, OTHER}
    assert len(session.head_calls) == 2


def test_dry_run_makes_no_request() -> None:
    session = FakeSession(FakeResponse(200, ok_headers()))
    made = publish_images.WranglerStore(session=session, dry_run=True)
    assert made.head(KEY) is True
    assert session.head_calls == []


def test_the_head_response_is_always_closed() -> None:
    """수백 번 부르는 경로다. 안 닫으면 연결이 쌓인다."""
    success = FakeResponse(200, ok_headers())
    assert store(FakeSession(success)).head(KEY) is True
    assert success.closed is True

    for response in (
        FakeResponse(404, ok_headers()),
        FakeResponse(200, ok_headers(length="0")),
        FakeResponse(200, ok_headers(content_type="text/html")),
        FakeResponse(200, ok_headers(length="not-a-number")),
    ):
        assert store(FakeSession(response)).head(KEY) is False
        assert response.closed is True, f"실패 경로({response.status_code})에서도 닫아야 한다"
