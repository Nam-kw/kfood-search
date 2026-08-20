"""robots.txt 정책 한 벌.

상품 수집(`HttpClient`)과 이미지 수집(`ImageFetcher`)이 같은 판단을 쓰게 한다.
정책을 두 벌로 두면 한쪽만 고치는 사고가 난다.

**가져오는 일은 이 모듈이 하지 않는다.** `loader` 로 주입받는다.
그래야 부르는 쪽이 자기 안전 규칙을 robots.txt 요청에도 적용할 수 있다.
이미지 쪽은 리다이렉트를 끄고 홉마다 목적지를 검사하는데, 여기서 평범한
`session.get()` 을 부르면 **이미지 URL 만 막히고 `/robots.txt` 는 리다이렉트를
그대로 따라가는** 구멍이 남는다.
"""

from __future__ import annotations

import urllib.robotparser
from typing import Callable, Dict, Optional
from urllib.parse import urljoin, urlparse


class RobotsDeniedError(RuntimeError):
    pass


class RobotsUnavailableError(RuntimeError):
    """robots.txt 를 확인하지 못했다. 허용으로 바꾸지 않는다."""


# robots.txt 본문을 돌려준다. 없으면(404) None 을 돌려준다.
RobotsLoader = Callable[[str], Optional[str]]


def origin_of(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class RobotsCache:
    """origin 별로 robots.txt 를 한 번만 읽고 판단을 재사용한다."""

    def __init__(self, loader: RobotsLoader) -> None:
        self._loader = loader
        self._parsers: Dict[str, urllib.robotparser.RobotFileParser] = {}

    def _parser(self, url: str) -> urllib.robotparser.RobotFileParser:
        origin = origin_of(url)
        cached = self._parsers.get(origin)
        if cached is not None:
            return cached

        robots_url = urljoin(origin, "/robots.txt")
        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(robots_url)

        body = self._loader(robots_url)
        # robots.txt 가 없는 사이트는 흔하다. 없음은 금지가 아니다.
        parser.parse([] if body is None else body.splitlines())

        self._parsers[origin] = parser
        return parser

    def allows(self, url: str, user_agent: str) -> bool:
        return self._parser(url).can_fetch(user_agent, url)

    def assert_allowed(self, url: str, user_agent: str) -> None:
        if not self.allows(url, user_agent):
            raise RobotsDeniedError(f"robots.txt disallows collection: {url}")
