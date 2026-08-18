from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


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


SHOPS: Dict[str, ShopConfig] = {
    "1004": ShopConfig("1004", "1004 Gourmet", "shopify", "https://1004gourmet.com", min_populated_pages=2),
    "asaks": ShopConfig("asaks", "ASAK Supermarket", "shopify", "https://asaksuae.com", min_populated_pages=2),
    "shinsunmi": ShopConfig("shinsunmi", "Shin Sun Mi Mart", "odoo", "https://shinsunmi.ae", min_populated_pages=2),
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
