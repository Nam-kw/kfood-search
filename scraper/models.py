from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


PRICE_STATUSES = {"valid", "explicit_free_promotion", "missing"}


@dataclass
class Product:
    source_product_id: str
    source_variant_id: Optional[str]
    variant_name: Optional[str]
    name_raw: str
    name_clean: str
    price: Optional[float]
    compare_at_price: Optional[float]
    availability: str
    url: str
    source_image_url: Optional[str] = None
    source_categories: List[str] = field(default_factory=list)
    category_ids: List[str] = field(default_factory=list)
    expiry_date: Optional[str] = None
    promotion_label: Optional[str] = None
    gtin_candidate: Optional[str] = None
    price_status: str = "valid"

    def record_id(self, shop: str) -> str:
        variant = self.source_variant_id or "_"
        return f"{shop}:{self.source_product_id}:{variant}"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CollectionResult:
    shop: str
    products: List[Product]
    discovered_count: int
    page_count: int
    warnings: List[str] = field(default_factory=list)

    @property
    def price_success_count(self) -> int:
        return sum(
            product.price_status in {"valid", "explicit_free_promotion"}
            for product in self.products
        )

    @property
    def price_success_rate(self) -> float:
        if self.discovered_count == 0:
            return 0.0
        return self.price_success_count / self.discovered_count

    @property
    def image_count(self) -> int:
        return sum(bool(product.source_image_url) for product in self.products)

    @property
    def image_coverage_rate(self) -> float:
        if not self.products:
            return 0.0
        return self.image_count / len(self.products)
