"""빠진 사진만 받는다는 계약을 고정한다.

shinsunmi 는 상품 990개 중 914개만 로컬에 있었다. 여기서 전량을 받으면
매장 서버에 40분어치 부담을 주면서 얻는 것이 없다. **정확히 빠진 것만** 골라야 한다.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "fetch_missing_images", ROOT / "scripts" / "fetch_missing_images.py"
)
fetch_missing_images = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_missing_images)

SHOP = "shinsunmi"


def build(tmp_path, products, existing_files):
    data_root = tmp_path / "data"
    (data_root / "shops").mkdir(parents=True)
    (data_root / "shops" / f"{SHOP}.json").write_text(
        json.dumps({"products": products}, ensure_ascii=False), encoding="utf-8"
    )
    images_root = tmp_path / "images"
    (images_root / SHOP).mkdir(parents=True)
    for name in existing_files:
        (images_root / SHOP / f"{name}.webp").write_bytes(b"x")
    return data_root, images_root


def ids(products):
    return [str(p["source_product_id"]) for p in products]


def test_only_products_without_a_local_file_are_fetched(tmp_path) -> None:
    products = [
        {"source_product_id": 1, "source_image_url": "https://shinsunmi.ae/a.jpg"},
        {"source_product_id": 2, "source_image_url": "https://shinsunmi.ae/b.jpg"},
        {"source_product_id": 3, "source_image_url": "https://shinsunmi.ae/c.jpg"},
    ]
    data_root, images_root = build(tmp_path, products, existing_files=["1", "3"])

    missing = fetch_missing_images.missing_products(data_root, images_root, SHOP)
    assert ids(missing) == ["2"], "이미 있는 사진을 다시 받으면 안 된다"


def test_products_without_an_image_url_are_skipped(tmp_path) -> None:
    products = [
        {"source_product_id": 1, "source_image_url": None},
        {"source_product_id": 2},
        {"source_product_id": 3, "source_image_url": "https://shinsunmi.ae/c.jpg"},
    ]
    data_root, images_root = build(tmp_path, products, existing_files=[])

    missing = fetch_missing_images.missing_products(data_root, images_root, SHOP)
    assert ids(missing) == ["3"], "주소가 없으면 받을 방법이 없다"


def test_images_of_products_that_disappeared_are_not_fetched(tmp_path) -> None:
    """예전 상품의 사진 파일이 남아 있어도 그 상품을 되살리지 않는다.

    shinsunmi 는 로컬 933장 중 19장이 현재 목록에 없는 예전 상품이었다.
    대상은 어디까지나 **현재 상품 목록**에서 고른다.
    """
    products = [{"source_product_id": 1, "source_image_url": "https://shinsunmi.ae/a.jpg"}]
    data_root, images_root = build(tmp_path, products, existing_files=["1", "9999"])

    missing = fetch_missing_images.missing_products(data_root, images_root, SHOP)
    assert missing == [], "예전 상품 파일이 남아 있어도 새 요청이 나가지 않는다"


def test_nothing_is_fetched_when_everything_is_present(tmp_path) -> None:
    products = [
        {"source_product_id": 1, "source_image_url": "https://shinsunmi.ae/a.jpg"},
        {"source_product_id": 2, "source_image_url": "https://shinsunmi.ae/b.jpg"},
    ]
    data_root, images_root = build(tmp_path, products, existing_files=["1", "2"])
    assert fetch_missing_images.missing_products(data_root, images_root, SHOP) == []
