"""robots.txt 처리의 현재 동작을 고정한다.

`HttpClient` 의 robots 로직은 이 파일이 생기기 전까지 테스트가 하나도 없었다.
`scraper/robots.py` 로 추출하기 전에 현재 동작을 여기서 못박아, 추출이
매일 도는 상품 수집의 판단을 바꾸지 않았음을 확인한다.

고정하는 계약은 넷이다.

    Disallow        거부한다
    404             허용으로 본다 (robots.txt 가 없는 사이트는 흔하다)
    전송 실패        허용이 아니라 예외다 ← 조용히 통과시키면 안 된다
    origin 별 캐시   같은 origin 은 robots.txt 를 다시 받지 않는다
"""

from __future__ import annotations

from typing import Dict, List

import pytest
import requests

from scraper.http import HttpClient, RobotsDeniedError


class FakeResponse:
    def __init__(self, status_code: int = 200, text: str = "") -> None:
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


class FakeSession:
    """URL 별 응답을 미리 정해두고, 요청 순서를 기록한다."""

    def __init__(self, routes: Dict[str, object]) -> None:
        self.routes = routes
        self.requested: List[str] = []

    def get(self, url: str, **_: object) -> FakeResponse:
        self.requested.append(url)
        outcome = self.routes[url]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_client(routes: Dict[str, object]) -> HttpClient:
    client = HttpClient(delay_seconds=0.0)
    client.session = FakeSession(routes)  # type: ignore[assignment]
    return client


def test_disallow_is_refused() -> None:
    client = make_client(
        {
            "https://shop.example/robots.txt": FakeResponse(
                text="User-agent: *\nDisallow: /\n"
            ),
        }
    )
    with pytest.raises(RobotsDeniedError):
        client.get("https://shop.example/products.json")


def test_allowed_path_passes_through() -> None:
    client = make_client(
        {
            "https://shop.example/robots.txt": FakeResponse(
                text="User-agent: *\nDisallow: /admin\n"
            ),
            "https://shop.example/products.json": FakeResponse(text="{}"),
        }
    )
    assert client.get("https://shop.example/products.json").text == "{}"


def test_missing_robots_is_treated_as_allowed() -> None:
    """robots.txt 가 없는 사이트는 흔하다. 404 를 금지로 읽으면 수집이 멈춘다."""
    client = make_client(
        {
            "https://shop.example/robots.txt": FakeResponse(status_code=404),
            "https://shop.example/products.json": FakeResponse(text="{}"),
        }
    )
    assert client.get("https://shop.example/products.json").text == "{}"


def test_transport_failure_is_not_permission() -> None:
    """robots.txt 를 못 받은 것을 '허용'으로 바꾸지 않는다.

    이 계약이 깨지면 상대 서버가 잠깐 흔들릴 때마다 금지 구역을 긁게 된다.
    """
    client = make_client(
        {
            "https://shop.example/robots.txt": requests.ConnectionError("boom"),
        }
    )
    with pytest.raises(RuntimeError):
        client.get("https://shop.example/products.json")


def test_robots_is_fetched_once_per_origin() -> None:
    client = make_client(
        {
            "https://shop.example/robots.txt": FakeResponse(text="User-agent: *\n"),
            "https://shop.example/a.json": FakeResponse(text="a"),
            "https://shop.example/b.json": FakeResponse(text="b"),
        }
    )
    client.get("https://shop.example/a.json")
    client.get("https://shop.example/b.json")

    session = client.session
    assert session.requested.count("https://shop.example/robots.txt") == 1  # type: ignore[attr-defined]


def test_each_origin_gets_its_own_robots() -> None:
    """호스트가 다르면 정책도 다르다. 한 곳의 허용이 다른 곳으로 번지지 않는다."""
    client = make_client(
        {
            "https://open.example/robots.txt": FakeResponse(text="User-agent: *\n"),
            "https://open.example/a.json": FakeResponse(text="a"),
            "https://closed.example/robots.txt": FakeResponse(
                text="User-agent: *\nDisallow: /\n"
            ),
        }
    )
    assert client.get("https://open.example/a.json").text == "a"
    with pytest.raises(RobotsDeniedError):
        client.get("https://closed.example/a.json")
