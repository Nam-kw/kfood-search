from __future__ import annotations

import os
import time
import urllib.robotparser
from dataclasses import dataclass
from typing import Dict
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class RobotsDeniedError(RuntimeError):
    pass


@dataclass
class HttpClient:
    delay_seconds: float = 1.0
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        contact = os.environ.get("KFOOD_BOT_CONTACT") or "contact-not-configured"
        self.user_agent = f"UAEKFoodSearchBot/0.1 ({contact})"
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
        self._robots: Dict[str, urllib.robotparser.RobotFileParser] = {}
        self._last_request_at: Dict[str, float] = {}

    def _robot_parser(self, url: str) -> urllib.robotparser.RobotFileParser:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._robots:
            return self._robots[origin]

        robots_url = urljoin(origin, "/robots.txt")
        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(robots_url)
        try:
            response = self.session.get(robots_url, timeout=self.timeout_seconds)
            if response.status_code == 404:
                parser.parse([])
            else:
                response.raise_for_status()
                parser.parse(response.text.splitlines())
        except requests.RequestException:
            # A robots.txt transport failure must not silently become permission.
            raise RuntimeError(f"Could not verify robots.txt at {robots_url}")
        self._robots[origin] = parser
        return parser

    def get(self, url: str) -> requests.Response:
        parser = self._robot_parser(url)
        if not parser.can_fetch(self.user_agent, url):
            raise RobotsDeniedError(f"robots.txt disallows collection: {url}")

        origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        elapsed = time.monotonic() - self._last_request_at.get(origin, 0.0)
        if elapsed < self.delay_seconds:
            time.sleep(self.delay_seconds - elapsed)

        response = self.session.get(url, timeout=self.timeout_seconds)
        self._last_request_at[origin] = time.monotonic()
        response.raise_for_status()
        return response
