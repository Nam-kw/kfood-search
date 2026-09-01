from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from scraper.localized import ALLOWED_LOCALES


@dataclass(frozen=True)
class LocalizedCatalog:
    """매장이 다른 언어로도 제공하는 상품 목록의 위치.

    **`publish` 는 수집과 별개다.** 설정을 추가했다는 이유로 공개되면,
    문제가 생겼을 때 되돌리려고 수집까지 꺼야 한다. 기본은 꺼짐이다.

    `base_url` 은 언어 경로까지 포함한 완전한 주소다. dkj 처럼 다른 언어가
    별도 서브도메인에 있는 매장도 같은 필드로 수용된다.
    """

    locale: str
    base_url: str
    publish: bool = False
    #: 한 번도 성공한 적이 없을 때 요구하는 최소 ID 확보율.
    #: **끝까지 정상적으로 순회한 경우에만 이 값을 본다.** 순회가 끊겼으면
    #: 확보율이 99% 여도 최초 실행에서는 하나도 적용하지 않는다.
    min_initial_coverage: float = 0.0

    def __post_init__(self) -> None:
        if self.locale not in ALLOWED_LOCALES:
            raise ValueError(f"허용하지 않는 언어 코드: {self.locale!r}")
        if not self.base_url.startswith("https://"):
            raise ValueError(f"현지화 경로는 HTTPS 여야 한다: {self.base_url!r}")
        if not 0.0 <= self.min_initial_coverage <= 1.0:
            raise ValueError(f"확보율은 0~1 이다: {self.min_initial_coverage!r}")


@dataclass(frozen=True)
class ShopConfig:
    id: str
    name: str
    platform: str
    base_url: str
    categories: List[int] = field(default_factory=list)
    request_delay_seconds: float = 1.0
    min_populated_pages: int = 1
    min_product_count: int = 1
    #: 튜플이다. frozen 인데 안에 바뀌는 기본 목록을 두면 얼어 있지 않다.
    localized_catalogs: Tuple[LocalizedCatalog, ...] = ()

    def __post_init__(self) -> None:
        seen = [c.locale for c in self.localized_catalogs]
        if len(seen) != len(set(seen)):
            raise ValueError(f"{self.id}: 언어가 중복됐다 {seen}")

    def published_locales(self) -> Tuple[str, ...]:
        """공개 인덱스에 내보낼 언어. 인덱서가 매장을 하드코딩하지 않게 한다."""
        return tuple(c.locale for c in self.localized_catalogs if c.publish)


def published_locales(shop_id: str) -> Tuple[str, ...]:
    """설정에 없는 매장은 빈 값. 저장 데이터에 이름이 있어도 공개하지 않는다."""
    config = SHOPS.get(shop_id)
    return config.published_locales() if config else ()


SHOPS: Dict[str, ShopConfig] = {
    "1004": ShopConfig(
        "1004",
        "1004 Gourmet",
        "shopify",
        "https://1004gourmet.com",
        min_populated_pages=2,
        # 2026-08-30 확인: 같은 상품 ID 로 한국어 제목을 돌려준다.
        #   Uni, Sea Urchin → 성게알 · Thai Hog Plum → 태국 호그 플럼
        localized_catalogs=(LocalizedCatalog(
            "ko", "https://1004gourmet.com/ko", publish=True, min_initial_coverage=0.80),),
    ),
    "asaks": ShopConfig("asaks", "ASAK Supermarket", "shopify", "https://asaksuae.com", min_populated_pages=2),
    "shinsunmi": ShopConfig(
        "shinsunmi",
        "Shin Sun Mi Mart",
        "odoo",
        "https://shinsunmi.ae",
        min_populated_pages=2,
        # 2026-09-01 확인: 같은 상품 ID 로 한국어 제목을 돌려준다. 1,025개 전수 일치.
        #   SHINSUNMI Wheat Udon Noodles 1KG → 신선미 생우동짜장 1KG
        localized_catalogs=(LocalizedCatalog(
            "ko", "https://shinsunmi.ae/ko_KR", publish=True, min_initial_coverage=0.80),),
    ),
    "onemart": ShopConfig(
        "onemart",
        "Dubai One Mart",
        "cafe24",
        "https://dubaionemart.com",
        categories=[23, 42, 44, 47, 48, 49, 82],
        min_populated_pages=2,
    ),
    "dkj": ShopConfig(
        "dkj",
        "DKJ Food UAE",
        "cafe24",
        "https://dkjfooduae.ae",
        categories=[26, 27, 28, 46, 47, 49, 50, 51, 52, 53],
        min_populated_pages=2,
    ),
    "hmart": ShopConfig(
        "hmart",
        "Hanarum Mart",
        "cafe24",
        "https://hmart-uae.com",
        # 79 (Most Added-to-Cart) and 83 (Most Sold) are recommendation
        # collections, so the catalogue is collected from the real categories.
        categories=[
            25,
            26,
            27,
            29,
            30,
            31,
            33,
            34,
            35,
            36,
            37,
            38,
            39,
            40,
            41,
            42,
            43,
            44,
            45,
            46,
            47,
            48,
            49,
            50,
            51,
            52,
            54,
            55,
            56,
            57,
            58,
            59,
            60,
            61,
            62,
            63,
            65,
            66,
            67,
            68,
            69,
            72,
            74,
            75,
            77,
            78,
        ],
        min_populated_pages=1,
        # A conservative first-run floor catches accidental collection from a
        # single promotion category. Later runs also use the 30% drop guard.
        min_product_count=100,
    ),
}
