"""이미지 전용 다운로더의 거부 계약을 사유별로 고정한다.

이 파일이 지키는 것은 "정상 이미지를 잘 받는다" 가 아니라
**"받으면 안 되는 것을 거부한다"** 이다. 거부가 조용히 사라지면
서버 메모리와 내부 주소가 열린다.
"""

from __future__ import annotations

import io
from typing import Dict, List, Optional

import pytest
import requests
from PIL import Image

from scraper import image_fetch
from scraper.image_fetch import FetchedImage, ImageFetcher, ImageRejected, normalize_source_key

HOST = "cdn.shopify.com"  # 허용 목록에 있는 호스트
ROBOTS = f"https://{HOST}/robots.txt"


def png_bytes(width: int = 40, height: int = 30) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        headers: Optional[Dict[str, str]] = None,
        body: bytes = b"",
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._body = body
        self.text = text
        self.closed = False

    def iter_content(self, chunk_size: int = 8192):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start : start + chunk_size]

    def close(self) -> None:
        self.closed = True


class FakeSession:
    def __init__(self, routes: Dict[str, object]) -> None:
        self.routes = routes
        self.requested: List[str] = []
        self.sent_headers: List[Dict[str, str]] = []
        self.sent_kwargs: List[Dict[str, object]] = []

    def get(self, url: str, headers=None, **kwargs: object):
        self.requested.append(url)
        self.sent_headers.append(dict(headers or {}))
        self.sent_kwargs.append(dict(kwargs))
        outcome = self.routes[url]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def image_response(body: bytes, content_type: str = "image/png", **headers) -> FakeResponse:
    return FakeResponse(200, {"Content-Type": content_type, **headers}, body)


def make_fetcher(routes: Dict[str, object], monkeypatch, resolves_to: str = "93.184.216.34"):
    """DNS 를 고정한다. 허용 호스트가 실제로 해석되면 테스트가 네트워크에 의존한다."""
    monkeypatch.setattr(
        image_fetch.socket,
        "getaddrinfo",
        lambda host, port, **kw: [(2, 1, 6, "", (resolves_to, port))],
    )
    routes.setdefault(ROBOTS, FakeResponse(200, {}, b"User-agent: *\n"))
    return ImageFetcher(session=FakeSession(routes), delay_seconds=0.0)


# ---- 거부 사유 ---------------------------------------------------------


def test_non_https_is_refused(monkeypatch) -> None:
    fetcher = make_fetcher({}, monkeypatch)
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"http://{HOST}/a.jpg")
    assert caught.value.reason == "scheme"


def test_host_outside_allowlist_is_refused(monkeypatch) -> None:
    """매장이 CDN 을 바꾸면 조용히 건너뛰지 않고 사유로 드러나야 한다."""
    fetcher = make_fetcher({}, monkeypatch)
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch("https://evil.example/a.jpg")
    assert caught.value.reason == "host_not_allowed"


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.1.1", "192.168.1.1"])
def test_internal_addresses_are_refused(monkeypatch, address: str) -> None:
    fetcher = make_fetcher({}, monkeypatch, resolves_to=address)
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "private_address"


def test_requests_never_follow_redirects_on_their_own(monkeypatch) -> None:
    """`allow_redirects=False` 를 실제로 넘기는지 본다.

    홉별 재검사 로직만 테스트하면 이 방어가 조용히 사라진다. 누군가
    `allow_redirects=True` 로 바꾸면 requests 가 내부에서 리다이렉트를
    따라가버려 우리 검사 루프에 302 가 도달하지 않는다. 그래도 다른
    테스트는 전부 통과한다(가짜 세션은 리다이렉트를 흉내내지 않으므로).
    """
    fetcher = make_fetcher(
        {f"https://{HOST}/a.png": image_response(png_bytes())}, monkeypatch
    )
    fetcher.fetch(f"https://{HOST}/a.png")

    assert fetcher.session.sent_kwargs, "요청이 한 번도 없었다"
    for kwargs in fetcher.session.sent_kwargs:
        assert kwargs.get("allow_redirects") is False


def test_redirect_to_internal_address_is_refused(monkeypatch) -> None:
    """최초 URL 이 안전해도 목적지가 안전하다는 뜻은 아니다."""
    calls = {"n": 0}

    def resolver(host, port, **kw):
        calls["n"] += 1
        # 첫 해석(원래 URL)은 공인 IP, 리다이렉트 목적지는 루프백
        address = "93.184.216.34" if calls["n"] <= 2 else "127.0.0.1"
        return [(2, 1, 6, "", (address, port))]

    monkeypatch.setattr(image_fetch.socket, "getaddrinfo", resolver)
    routes = {
        ROBOTS: FakeResponse(200, {}, b"User-agent: *\n"),
        f"https://{HOST}/a.jpg": FakeResponse(302, {"Location": f"https://{HOST}/inner.jpg"}),
    }
    fetcher = ImageFetcher(session=FakeSession(routes), delay_seconds=0.0)
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "private_address"


def test_declared_length_over_cap_is_refused(monkeypatch) -> None:
    fetcher = make_fetcher(
        {
            f"https://{HOST}/a.jpg": image_response(
                png_bytes(), **{"Content-Length": str(image_fetch.MAX_BYTES + 1)}
            )
        },
        monkeypatch,
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "too_large"


def test_streamed_body_over_cap_is_cut_off(monkeypatch) -> None:
    """Content-Length 를 속여도 누적 바이트에서 걸려야 한다."""
    monkeypatch.setattr(image_fetch, "MAX_BYTES", 1024)
    fetcher = make_fetcher(
        {f"https://{HOST}/a.jpg": image_response(b"x" * 4096)}, monkeypatch
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "too_large"


def test_non_image_content_type_is_refused_before_reading(monkeypatch) -> None:
    """거대한 SVG 나 가짜 응답이 메모리에 오르기 전에 끊는다."""
    response = FakeResponse(200, {"Content-Type": "image/svg+xml"}, b"<svg/>" * 10000)
    fetcher = make_fetcher({f"https://{HOST}/a.svg": response}, monkeypatch)
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.svg")
    assert caught.value.reason == "bad_content_type"
    assert response.closed


def test_pixel_cap_is_enforced(monkeypatch) -> None:
    """Pillow 기본값은 1억 7,895만 픽셀까지 경고만 하고 통과시킨다. 우리 상한이 따로 있다."""
    monkeypatch.setattr(image_fetch, "MAX_PIXELS", 100)
    fetcher = make_fetcher(
        {f"https://{HOST}/a.png": image_response(png_bytes(40, 30))}, monkeypatch
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.png")
    assert caught.value.reason == "too_many_pixels"


def test_undecodable_body_is_refused(monkeypatch) -> None:
    fetcher = make_fetcher(
        {f"https://{HOST}/a.png": image_response(b"not an image at all")}, monkeypatch
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.png")
    assert caught.value.reason == "decode_failed"


def test_robots_disallow_becomes_image_rejected(monkeypatch) -> None:
    """RobotsDeniedError 를 그대로 올리지 않고 경계에서 변환한다."""
    fetcher = make_fetcher(
        {ROBOTS: FakeResponse(200, {}, b"User-agent: *\nDisallow: /\n")}, monkeypatch
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "robots"


def test_robots_request_also_checks_redirect_target(monkeypatch) -> None:
    """이미지 URL 만 막고 /robots.txt 는 리다이렉트를 따라가는 구멍이 없어야 한다."""
    calls = {"n": 0}

    def resolver(host, port, **kw):
        calls["n"] += 1
        address = "93.184.216.34" if calls["n"] == 1 else "127.0.0.1"
        return [(2, 1, 6, "", (address, port))]

    monkeypatch.setattr(image_fetch.socket, "getaddrinfo", resolver)
    routes = {ROBOTS: FakeResponse(302, {"Location": f"https://{HOST}/internal-robots"})}
    fetcher = ImageFetcher(session=FakeSession(routes), delay_seconds=0.0)

    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "private_address"
    assert f"https://{HOST}/internal-robots" not in fetcher.session.requested


def test_robots_is_rechecked_at_each_redirect_hop(monkeypatch) -> None:
    """최초 URL 이 허용이어도 목적지가 허용이라는 뜻은 아니다.

    같은 호스트라도 /allowed 에서 /private 로 보내면 규칙이 달라진다.
    robots 를 최초 URL 에서 한 번만 보면 이 경로가 그대로 통과한다.
    """
    fetcher = make_fetcher(
        {
            ROBOTS: FakeResponse(200, {}, b"User-agent: *\nDisallow: /private\n"),
            f"https://{HOST}/allowed.jpg": FakeResponse(
                302, {"Location": f"https://{HOST}/private/secret.jpg"}
            ),
            f"https://{HOST}/private/secret.jpg": image_response(png_bytes()),
        },
        monkeypatch,
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/allowed.jpg")
    assert caught.value.reason == "robots"
    assert f"https://{HOST}/private/secret.jpg" not in fetcher.session.requested


def test_oversized_robots_declared_length_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(image_fetch, "MAX_ROBOTS_BYTES", 64)
    fetcher = make_fetcher(
        {
            ROBOTS: FakeResponse(
                200, {"Content-Length": "999999"}, b"User-agent: *\n"
            )
        },
        monkeypatch,
    )
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "robots"


def test_oversized_robots_body_is_cut_off(monkeypatch) -> None:
    """Content-Length 를 속여도 누적 바이트에서 걸려야 한다.

    이미지 본문에만 상한을 두면 robots.txt 로 같은 공격이 그대로 통한다.
    """
    monkeypatch.setattr(image_fetch, "MAX_ROBOTS_BYTES", 64)
    fetcher = make_fetcher({ROBOTS: FakeResponse(200, {}, b"#" * 4096)}, monkeypatch)
    with pytest.raises(ImageRejected) as caught:
        fetcher.fetch(f"https://{HOST}/a.jpg")
    assert caught.value.reason == "robots"


def test_default_session_has_limited_retries() -> None:
    """4,800장을 받는 동안 일시적인 5xx 하나로 그 상품만 사진을 잃지 않게 한다."""
    fetcher = ImageFetcher()
    adapter = fetcher.session.get_adapter("https://cdn.shopify.com/a.jpg")
    retry = adapter.max_retries
    assert retry.total == 3
    assert 429 in retry.status_forcelist and 503 in retry.status_forcelist
    # 리다이렉트는 우리가 홉마다 검사하며 따라간다. urllib3 이 대신 따라가면 안 된다.
    # 기본값 None 은 "total 에 맡긴다" 라서 명시적으로 꺼둔 것과 다르다.
    assert retry.redirect is not None and not retry.redirect


# ---- 정상 경로 ---------------------------------------------------------


def test_successful_fetch_returns_converted_webp(monkeypatch) -> None:
    fetcher = make_fetcher(
        {
            f"https://{HOST}/a.png": image_response(
                png_bytes(), ETag='"abc"', **{"Last-Modified": "Wed, 19 Aug 2026 19:29:49 GMT"}
            )
        },
        monkeypatch,
    )
    result = fetcher.fetch(f"https://{HOST}/a.png")

    assert isinstance(result, FetchedImage)
    assert result.converted[:4] == b"RIFF" and result.converted[8:12] == b"WEBP"
    assert result.etag == '"abc"'
    assert result.last_modified == "Wed, 19 Aug 2026 19:29:49 GMT"
    assert result.source_content_type == "image/png"

    import hashlib

    assert result.content_hash == hashlib.sha256(result.converted).hexdigest()


def test_not_modified_returns_none(monkeypatch) -> None:
    """None 은 오직 304 다. 실패에는 쓰지 않는다."""
    fetcher = make_fetcher({f"https://{HOST}/a.png": FakeResponse(304)}, monkeypatch)
    assert fetcher.fetch(f"https://{HOST}/a.png", etag='"abc"') is None


def test_etag_wins_over_last_modified(monkeypatch) -> None:
    fetcher = make_fetcher({f"https://{HOST}/a.png": FakeResponse(304)}, monkeypatch)
    fetcher.fetch(f"https://{HOST}/a.png", etag='"abc"', last_modified="whenever")
    sent = fetcher.session.sent_headers[-1]
    assert sent["If-None-Match"] == '"abc"'
    assert "If-Modified-Since" not in sent


def test_last_modified_used_when_no_etag(monkeypatch) -> None:
    """ETag 를 주지 않는 호스트 3곳이 전체 사진의 71% 를 차지한다."""
    fetcher = make_fetcher({f"https://{HOST}/a.png": FakeResponse(304)}, monkeypatch)
    fetcher.fetch(f"https://{HOST}/a.png", last_modified="Wed, 19 Aug 2026 19:29:49 GMT")
    sent = fetcher.session.sent_headers[-1]
    assert sent["If-Modified-Since"] == "Wed, 19 Aug 2026 19:29:49 GMT"
    assert "If-None-Match" not in sent


def test_original_image_smaller_than_card_is_not_upscaled(monkeypatch) -> None:
    """hmart(226px)·onemart(322px)는 원본이 카드보다 작다. 늘리면 화질만 나빠진다."""
    fetcher = make_fetcher(
        {f"https://{HOST}/a.png": image_response(png_bytes(200, 150))}, monkeypatch
    )
    result = fetcher.fetch(f"https://{HOST}/a.png")
    assert (result.width, result.height) == (200, 150)


# ---- 정규화 ------------------------------------------------------------


def test_shopify_version_param_is_stripped() -> None:
    assert (
        normalize_source_key("https://cdn.shopify.com/a.jpg?v=12345")
        == "https://cdn.shopify.com/a.jpg"
    )


def test_shinsunmi_unique_param_is_stripped() -> None:
    """이 한 줄이 매일 218장 헛수집을 막는다."""
    assert (
        normalize_source_key("https://shinsunmi.ae/img/a.jpg?unique=8bde86a")
        == "https://shinsunmi.ae/img/a.jpg"
    )
    assert normalize_source_key(
        "https://shinsunmi.ae/img/a.jpg?unique=8bde86a"
    ) == normalize_source_key("https://shinsunmi.ae/img/a.jpg?unique=85bf30b")


def test_unknown_params_are_preserved() -> None:
    """?variant=red 같은 의미 있는 쿼리까지 날리면 서로 다른 사진이 같은 것이 된다."""
    assert (
        normalize_source_key("https://cdn.shopify.com/a.jpg?variant=red")
        == "https://cdn.shopify.com/a.jpg?variant=red"
    )
    assert (
        normalize_source_key("https://cdn.shopify.com/a.jpg?v=1&variant=red")
        == "https://cdn.shopify.com/a.jpg?variant=red"
    )


def test_hosts_without_rules_keep_their_query() -> None:
    assert (
        normalize_source_key("https://dkjfooduae.ae/a.jpg?size=large")
        == "https://dkjfooduae.ae/a.jpg?size=large"
    )
