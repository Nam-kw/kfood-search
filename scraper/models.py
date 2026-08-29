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
    # 매장이 준 원본 신호. **분류에 쓰지 않는다.** `source_categories` 가
    # 분류기가 소비하는 라이브 전선이고, 이 셋은 그 옆에 쌓아 두는 정보함이다.
    #
    # `None` 과 빈 값은 다르다.
    #   필드 없음   이 어댑터는 그 신호를 수집하지 않는다 (미확인)
    #   "" 또는 []  수집했는데 원본이 비어 있었다 (확인 완료)
    # 나중에 분류 신뢰도를 계산할 때 둘을 구분해야 한다.
    source_product_type: Optional[str] = None
    source_tags: Optional[List[str]] = None
    source_collections: Optional[List[str]] = None
    category_ids: List[str] = field(default_factory=list)
    # 매장이 다른 언어로도 제공하는 이름. **표시와 검색에만 쓴다.**
    # 분류기·이미지·재고는 계속 name_clean 과 영문 경로의 값을 본다.
    #
    # 상품에는 실제 값만 적는다. "수집했는데 없었다" 는 매장 meta 의
    # localized_names 상태로 기록한다. 수천 행에 빈 맵을 적지 않는다.
    #
    # variant 이름은 담지 않는다. 다중 variant 가 있는 매장(asaks 4개 상품)과
    # 다른 언어판이 있는 매장(1004·shinsunmi·dkj)의 교집합이 없어서, 넣어도
    # 쓸 데가 없다. 필요해지면 그때 공개 인덱스·검색까지 함께 연결한다.
    localized_names: Optional[Dict[str, str]] = None
    expiry_date: Optional[str] = None
    promotion_label: Optional[str] = None
    gtin_candidate: Optional[str] = None
    price_status: str = "valid"

    def record_id(self, shop: str) -> str:
        variant = self.source_variant_id or "_"
        return f"{shop}:{self.source_product_id}:{variant}"

    #: `None` 일 때 JSON 에서 통째로 빼는 필드. "미수집" 과 "확인했는데 없음" 을
    #: 구분하기 위해서다. 비-Shopify 매장 2,887개에 빈 값을 적지 않는다.
    #:
    #: 새 필드를 여기 넣지 않으면 지원하지 않는 매장의 전 상품에 `null` 이
    #: 박힌다. 파일이 커지고 diff 가 의미를 잃는다.
    OPTIONAL_SOURCE_FIELDS = (
        "source_product_type", "source_tags", "source_collections",
        "localized_names",
    )

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        for name in self.OPTIONAL_SOURCE_FIELDS:
            if payload.get(name) is None:
                payload.pop(name, None)
        return payload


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
