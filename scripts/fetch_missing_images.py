"""현재 상품 중 **로컬 사진이 없는 것만** 받는다. 전량 재수집이 아니다.

shinsunmi 는 상품 990개 중 914개만 로컬에 사진이 있었다. 76개가 빠져 있다.
그 76개만 매장 서버에 요청한다. 나머지 914장을 다시 받으면 매장 서버에
40분어치 부담을 주면서 얻는 것이 없다.

**레거시 `image_mirror.py` 의 다운로드 경로를 쓰지 않는다.** 그쪽은 허용 호스트
검사도, 사설 IP 차단도, 홉별 재검사도, 크기·픽셀 상한도 없다. 안전 계약을
가진 `ImageFetcher` 를 그대로 쓴다.

받은 결과는 `public/images/{shop}/{product_id}.webp` 로 저장한다. 그다음은
기존 경로 그대로다.

    .venv/bin/python -m scraper.image_bootstrap --shops {shop}
    .venv/bin/python scripts/publish_images.py --shop {shop}

실행:
    .venv/bin/python scripts/fetch_missing_images.py --shop shinsunmi
    .venv/bin/python scripts/fetch_missing_images.py --shop shinsunmi --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper.image_fetch import ImageFetcher, ImageRejected  # noqa: E402


def missing_products(data_root: Path, images_root: Path, shop: str) -> List[Dict[str, Any]]:
    """받아야 할 상품만 고른다.

    세 조건을 모두 만족해야 한다. 하나라도 빠지면 필요 없는 요청이 나간다.

        source_image_url 이 있다
        현재 상품 목록에 있다      (예전 상품의 사진은 다시 받지 않는다)
        public/images/{shop}/{product_id}.webp 가 없다
    """
    with (data_root / "shops" / f"{shop}.json").open(encoding="utf-8") as handle:
        products = json.load(handle).get("products", [])

    have = {path.stem for path in (images_root / shop).glob("*.webp")}
    return [
        product
        for product in products
        if product.get("source_image_url") and str(product["source_product_id"]) not in have
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch only the images a shop is missing")
    parser.add_argument("--shop", required=True)
    parser.add_argument("--data", default="data")
    parser.add_argument("--images", default="public/images")
    parser.add_argument("--dry-run", action="store_true", help="받지 않고 대상만 센다")
    args = parser.parse_args()

    data_root = (ROOT / args.data).resolve()
    images_root = (ROOT / args.images).resolve()
    targets = missing_products(data_root, images_root, args.shop)

    print(f"{args.shop}: 받을 대상 {len(targets)}개")
    if args.dry_run or not targets:
        return 0

    shop_dir = images_root / args.shop
    shop_dir.mkdir(parents=True, exist_ok=True)

    fetcher = ImageFetcher()
    saved = 0
    errors: Dict[str, int] = {}

    for product in targets:
        product_id = str(product["source_product_id"])
        try:
            image = fetcher.fetch(product["source_image_url"])
        except ImageRejected as error:
            # 클래스 이름이 아니라 reason 으로 센다. 하나로 뭉치면 용량 초과인지
            # Content-Type 문제인지 픽셀 초과인지 알 수 없게 된다.
            errors[error.reason] = errors.get(error.reason, 0) + 1
            continue
        except Exception as error:  # noqa: BLE001 - 한 건 실패가 나머지를 막지 않는다
            errors[type(error).__name__] = errors.get(type(error).__name__, 0) + 1
            continue

        if image is None:  # 304. 로컬에 없는데 304 면 서버 쪽이 이상한 것이다
            errors["not_modified"] = errors.get("not_modified", 0) + 1
            continue

        (shop_dir / f"{product_id}.webp").write_bytes(image.converted)
        saved += 1

    print(f"저장 {saved} / 실패 {sum(errors.values())}")
    for reason, count in sorted(errors.items()):
        print(f"  {reason}: {count}")
    return 0 if saved == len(targets) else 1


if __name__ == "__main__":
    raise SystemExit(main())
