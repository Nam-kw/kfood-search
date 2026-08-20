"""상품 이미지 전용 안전 다운로더.

상품 수집이 쓰는 `HttpClient` 와 왜 따로 두는가:

- 이미지는 **바이너리를 디코딩**한다. 상품 수집은 텍스트만 다룬다.
  디코딩은 공격 표면이 다르다(압축 폭탄, 위장한 비이미지)
- 안전한 이미지 요청에는 `stream=True`, 자동 리다이렉트 해제, 홉마다 목적지
  재검사가 필요한데 `HttpClient.get()` 은 셋 다 지원하지 않는다
- `HttpClient` 는 **매일 자동으로 도는 가격 수집**이 쓴다. 이미지 요구사항
  때문에 그 파이프라인을 흔들면 안 된다

robots 정책만 `scraper/robots.py` 로 공유한다.

반환 계약은 셋뿐이다.

    FetchedImage   정상 200 + 변환 성공
    None           오직 HTTP 304
    ImageRejected  그 밖의 모든 실패와 거부

`None` 을 실패에도 쓰지 않는다. 부르는 쪽이 304 와 실패를 구분하지 못하면
조건부 요청의 의미가 사라진다.
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import os
import socket
import time
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, Optional, Set
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from PIL import Image
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from scraper.robots import RobotsCache, RobotsDeniedError

# 카드 렌더 크기(141~354px)의 레티나 2배를 덮는다. 원본이 작으면 확대하지 않는다.
MAX_WIDTH = 560
WEBP_QUALITY = 80

# 실측 원본 중앙값은 매장별 18~78KB 다. 10MB 는 정상 상품 사진이 닿을 수 없는 선이다.
MAX_BYTES = 10 * 1024 * 1024

# Pillow 기본값은 약 1억 7,895만 픽셀까지 경고만 하고 통과시킨다(그 두 배부터 차단).
# 4000×4000 이면 실측 최대 원본(1558px)의 두 배가 넘고, 메모리는 48MB 선에서 묶인다.
MAX_PIXELS = 4000 * 4000

MAX_REDIRECTS = 5

# robots.txt 는 텍스트라 작다. 큰 것이 오면 정상이 아니다.
MAX_ROBOTS_BYTES = 512 * 1024

ALLOWED_CONTENT_TYPES: FrozenSet[str] = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif", "image/avif"}
)

# 2026-08-20 실측으로 확정한 이미지 호스트 5곳. 매장이 CDN 을 바꾸면 조용히
# 건너뛰지 않고 host_not_allowed 로 드러나야 한다.
ALLOWED_HOSTS: FrozenSet[str] = frozenset(
    {
        "cdn.shopify.com",
        "dkjfooduae.ae",
        "shinsunmi.ae",
        "ecimg.cafe24img.com",
        "hmart-uae.com",
    }
)

# 내용과 무관하게 매번 바뀌는 파라미터만 지운다. 쿼리 전체를 지우면
# `?variant=red` 같은 의미 있는 값까지 날아간다. 모르는 파라미터는 보존한다.
STRIP_PARAMS: Dict[str, Set[str]] = {
    "cdn.shopify.com": {"v"},
    "shinsunmi.ae": {"unique"},
}


def _build_session() -> requests.Session:
    """`HttpClient` 와 같은 수준의 제한된 재시도를 붙인다.

    4,800장을 받는 동안 일시적인 5xx 하나로 그 상품만 사진을 잃는 것은 아깝다.
    다만 재시도는 요청 자체를 다시 보내는 일이므로, 홉별 안전 검사가 이미 끝난
    URL 에만 적용된다(리다이렉트는 여기서 따라가지 않는다).
    """
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        redirect=False,  # 리다이렉트는 우리가 직접 검사하며 따라간다
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


class ImageRejected(Exception):
    """이미지를 받지 않기로 했다. `reason` 으로 사유를 집계한다.

    사유별 예외 클래스를 만들지 않는 이유는, 부르는 쪽이 사유를 세기만 하고
    다르게 처리하지 않기 때문이다. 클래스가 늘어도 얻는 것이 없다.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class FetchedImage:
    normalized_source_key: str  # manifest 비교 키
    content_hash: str  # 변환 완료 WebP 의 sha256. R2 객체 키가 된다
    converted: bytes  # 업로드할 WebP 바이트. manifest 에 넣지 않는다
    width: int
    height: int
    etag: Optional[str]
    last_modified: Optional[str]
    source_content_type: str  # 진단용. manifest 에 넣지 않는다


def normalize_source_key(url: str) -> str:
    """변경 감지에 쓸 비교 키. 실제 요청에는 원본 URL 을 그대로 쓴다.

    shinsunmi 는 내용이 그대로여도 매일 `?unique=` 가 바뀐다. 이를 이미지
    변경으로 읽으면 매일 218장을 헛되이 다시 받는다.
    """
    parsed = urlparse(url)
    strip = STRIP_PARAMS.get(parsed.netloc.lower())
    if not strip or not parsed.query:
        return url
    kept = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k not in strip]
    return urlunparse(parsed._replace(query=urlencode(kept)))


def _assert_safe_url(url: str) -> None:
    """scheme · 호스트 허용 목록 · 목적지 IP 를 본다. 리다이렉트 홉마다 다시 부른다."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ImageRejected("scheme", parsed.scheme or "(none)")

    host = parsed.hostname or ""
    if host.lower() not in ALLOWED_HOSTS:
        raise ImageRejected("host_not_allowed", host)

    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as error:
        raise ImageRejected("private_address", f"{host} 해석 실패") from error

    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            raise ImageRejected("private_address", f"{host} → {address}")

    # ponytail: 해석과 연결 사이의 DNS 재바인딩은 막지 않는다. URL 출처가 매장
    # 6곳의 자체 API 라 위협 모델 밖이다. 필요해지면 해석한 IP 로 직접 연결한다.


def _read_capped(response: requests.Response, limit: int, reason: str) -> bytes:
    """스트리밍으로 받되 상한을 넘으면 즉시 끊는다.

    `.content` 나 `.text` 는 응답 전체를 메모리에 올린다. 거대한 응답이 오면
    먼저 다 받고 나서야 거부하게 되므로, 거부의 의미가 없다.
    """
    declared = response.headers.get("Content-Length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise ImageRejected(reason, f"Content-Length {declared}")

    chunks = []
    total = 0
    for chunk in response.iter_content(chunk_size=64 * 1024):
        total += len(chunk)
        if total > limit:
            response.close()
            raise ImageRejected(reason, f"{total} bytes 초과")
        chunks.append(chunk)
    return b"".join(chunks)


def _convert(raw: bytes) -> tuple[bytes, int, int]:
    """카드 크기 WebP 로 바꾼다. 픽셀 상한 검사가 디코딩 중에 일어나야 하므로 여기 있다."""
    try:
        with Image.open(io.BytesIO(raw)) as image:
            width, height = image.size
            if width * height > MAX_PIXELS:
                raise ImageRejected("too_many_pixels", f"{width}x{height}")
            image.load()
            converted = image.convert("RGB")
            if width > MAX_WIDTH:
                converted = converted.resize(
                    (MAX_WIDTH, max(1, round(height * MAX_WIDTH / width))), Image.LANCZOS
                )
            buffer = io.BytesIO()
            converted.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=6)
            return buffer.getvalue(), converted.width, converted.height
    except ImageRejected:
        raise
    except Exception as error:  # noqa: BLE001 - Pillow 는 다양한 예외를 던진다
        raise ImageRejected("decode_failed", type(error).__name__) from error


class ImageFetcher:
    """세션을 주입받는다. 목킹 라이브러리 없이 전부 테스트할 수 있어야 한다."""

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        delay_seconds: float = 0.4,
        timeout_seconds: float = 30.0,
    ) -> None:
        contact = os.environ.get("KFOOD_BOT_CONTACT") or "https://korea-in-uae.com/"
        self.user_agent = f"KoreaInUAEbot/0.1 ({contact})"
        self.delay_seconds = delay_seconds
        self.timeout_seconds = timeout_seconds
        self.session = session or _build_session()
        self._last_request_at: Dict[str, float] = {}
        self._robots = RobotsCache(self._load_robots)

    # ---- robots -------------------------------------------------------

    def _load_robots(self, robots_url: str) -> Optional[str]:
        """robots.txt 도 같은 안전 검사를 통과해야 한다.

        평범한 `session.get()` 을 부르면 자동 리다이렉트가 켜져 있어, 이미지 URL 은
        홉마다 막으면서 `/robots.txt` 가 사설 IP 로 보내는 경로는 그대로 따라가게 된다.
        검사 구멍이 robots 요청 쪽에 남는다.

        `check_robots=False` 로 부른다. robots.txt 를 받으려고 robots.txt 를
        확인하면 무한 재귀가 된다.
        """
        try:
            response = self._request(
                robots_url, headers={}, stream=True, check_robots=False
            )
        except ImageRejected:
            raise
        except requests.RequestException as error:
            raise ImageRejected("robots", f"{robots_url} 확인 실패") from error

        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            response.close()
            raise ImageRejected("robots", f"{robots_url} → {response.status_code}")

        # 본문에도 상한이 필요하다. `.text` 는 거대한 robots.txt 를 통째로 올린다.
        body = _read_capped(response, MAX_ROBOTS_BYTES, "robots")
        return body.decode("utf-8", errors="replace")

    def _assert_robots_allowed(self, url: str) -> None:
        try:
            self._robots.assert_allowed(url, self.user_agent)
        except RobotsDeniedError as error:
            # robots 모듈이 이미지 모듈을 알게 하지 않는다. 경계에서 변환한다.
            raise ImageRejected("robots", url) from error

    # ---- 요청 ---------------------------------------------------------

    def _throttle(self, url: str) -> None:
        origin = urlparse(url).netloc
        elapsed = time.monotonic() - self._last_request_at.get(origin, 0.0)
        if elapsed < self.delay_seconds:
            time.sleep(self.delay_seconds - elapsed)
        self._last_request_at[origin] = time.monotonic()

    def _request(
        self,
        url: str,
        headers: Dict[str, str],
        stream: bool,
        check_robots: bool = True,
    ) -> requests.Response:
        """리다이렉트를 직접 따라가며 홉마다 목적지를 다시 검사한다.

        **robots 도 홉마다 다시 본다.** 같은 호스트라도 `/allowed` 에서 `/private`
        로 보내면 규칙이 달라질 수 있고, 다른 호스트면 정책 자체가 다르다.
        `check_robots=False` 는 robots.txt 를 받으러 가는 경우뿐이다(재귀 방지).
        """
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            _assert_safe_url(current)
            if check_robots:
                self._assert_robots_allowed(current)
            self._throttle(current)
            response = self.session.get(
                current,
                headers={"User-Agent": self.user_agent, **headers},
                timeout=self.timeout_seconds,
                allow_redirects=False,
                stream=stream,
            )
            if response.status_code not in (301, 302, 303, 307, 308):
                return response

            location = response.headers.get("Location")
            response.close()
            if not location:
                raise ImageRejected("redirect_blocked", "Location 없음")
            current = requests.compat.urljoin(current, location)

        raise ImageRejected("redirect_blocked", f"{MAX_REDIRECTS}회 초과")

    # ---- 진입점 -------------------------------------------------------

    def fetch(
        self,
        url: str,
        *,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
    ) -> Optional[FetchedImage]:
        # 안전 검사와 robots 는 `_request` 가 홉마다 수행한다. 여기서 미리 하지 않는다.

        # ETag 가 있으면 그것을, 없으면 Last-Modified 를 쓴다. 실측상 이미지
        # 호스트 5곳 중 3곳(전체 사진의 71%)이 ETag 를 주지 않는다.
        headers: Dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag
        elif last_modified:
            headers["If-Modified-Since"] = last_modified

        try:
            response = self._request(url, headers=headers, stream=True)
        except requests.RequestException as error:
            raise ImageRejected("http_error", type(error).__name__) from error

        if response.status_code == 304:
            response.close()
            return None
        if response.status_code >= 400:
            response.close()
            raise ImageRejected("http_error", str(response.status_code))

        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type not in ALLOWED_CONTENT_TYPES:
            response.close()
            raise ImageRejected("bad_content_type", content_type or "(none)")

        raw = _read_capped(response, MAX_BYTES, "too_large")
        converted, width, height = _convert(raw)

        return FetchedImage(
            normalized_source_key=normalize_source_key(url),
            content_hash=hashlib.sha256(converted).hexdigest(),
            converted=converted,
            width=width,
            height=height,
            etag=response.headers.get("ETag"),
            last_modified=response.headers.get("Last-Modified"),
            source_content_type=content_type,
        )
