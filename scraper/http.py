from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Dict, Optional
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from scraper.robots import RobotsCache, RobotsDeniedError

# robots 정책은 scraper/robots.py 한 곳에 있다. 여기서 재수출하는 것은
# 기존 import 경로(`from scraper.http import RobotsDeniedError`)를 살려두기 위해서다.
__all__ = ["HttpClient", "RobotsDeniedError"]


@dataclass
class HttpClient:
    delay_seconds: float = 1.0
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        contact = os.environ.get("KFOOD_BOT_CONTACT") or "https://korea-in-uae.com/"
        self.user_agent = f"KoreaInUAEbot/0.1 ({contact})"
        retry = Retry(
            total=3,
            connect=3,
            read=3,
            backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept-Language": "ko,en;q=0.8",
            }
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self._robots = RobotsCache(self._load_robots)
        self._last_request_at: Dict[str, float] = {}

    def _load_robots(self, robots_url: str) -> Optional[str]:
        """상품 수집 방식 그대로 robots.txt 를 가져온다.

        404 는 본문 없음(None)으로 돌려 '금지 아님'이 되게 하고, 전송 실패는
        예외로 올린다. **robots.txt 를 못 받은 것을 허용으로 바꾸지 않는다.**
        """
        try:
            response = self.session.get(robots_url, timeout=self.timeout_seconds)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.text
        except requests.RequestException:
            raise RuntimeError(f"Could not verify robots.txt at {robots_url}")

    def get(self, url: str) -> requests.Response:
        self._robots.assert_allowed(url, self.user_agent)

        origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        elapsed = time.monotonic() - self._last_request_at.get(origin, 0.0)
        if elapsed < self.delay_seconds:
            time.sleep(self.delay_seconds - elapsed)

        response = self.session.get(url, timeout=self.timeout_seconds)
        self._last_request_at[origin] = time.monotonic()
        response.raise_for_status()
        return response
