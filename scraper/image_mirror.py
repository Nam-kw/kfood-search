"""상품 이미지를 한 번 받아 카드 크기 WebP 로 저장한다.

매일 자동으로 도는 파이프라인이 아니다. 상품 사진은 거의 바뀌지 않으므로
사람이 필요할 때 실행한다. 기본은 이미 있는 파일을 건너뛰므로, 신규 상품이
생겼을 때 다시 돌리면 새 것만 받는다.

저장 경로는 `public/images/{shop}/{product_id}.webp` 이다.
매장이 사진 사용 중지를 요청하면 해당 매장 디렉터리를 통째로 지우면 된다.

실행:
    .venv/bin/python -m scraper.image_mirror                 # 없는 것만
    .venv/bin/python -m scraper.image_mirror --shops hmart   # 한 매장만
    .venv/bin/python -m scraper.image_mirror --force         # 전부 다시
"""

from __future__ import annotations

import argparse
import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from PIL import Image

from scraper.http import HttpClient, RobotsDeniedError

# 카드 렌더 크기는 CSS 기준 141~354px 이고, 레티나에서는 그 두 배가 필요하다.
# 560px 이면 모바일과 데스크톱 레티나를 모두 덮는다. 원본이 이보다 작으면 확대하지 않는다.
MAX_WIDTH = 560
WEBP_QUALITY = 80


@dataclass
class MirrorResult:
    shop: str
    skipped: int = 0
    saved: int = 0
    failed: int = 0
    bytes_written: int = 0
    errors: Dict[str, int] = field(default_factory=dict)


def _load_products(data_root: Path, shop: str) -> List[Dict[str, Any]]:
    path = data_root / "shops" / f"{shop}.json"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return json.load(handle).get("products", [])


def _convert(raw: bytes) -> bytes:
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        width, height = image.size
        converted = image.convert("RGB")
        if width > MAX_WIDTH:
            converted = converted.resize(
                (MAX_WIDTH, max(1, round(height * MAX_WIDTH / width))), Image.LANCZOS
            )
        buffer = io.BytesIO()
        converted.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=6)
        return buffer.getvalue()


def mirror_shop(
    client: HttpClient,
    shop: str,
    products: List[Dict[str, Any]],
    images_root: Path,
    force: bool,
) -> MirrorResult:
    result = MirrorResult(shop=shop)
    shop_dir = images_root / shop
    shop_dir.mkdir(parents=True, exist_ok=True)

    targets = [p for p in products if p.get("source_image_url")]
    for index, product in enumerate(targets, start=1):
        product_id = str(product.get("source_product_id"))
        destination = shop_dir / f"{product_id}.webp"

        if destination.exists() and not force:
            result.skipped += 1
            continue

        try:
            raw = client.get(product["source_image_url"]).content
            converted = _convert(raw)
        except RobotsDeniedError:
            result.failed += 1
            result.errors["robots"] = result.errors.get("robots", 0) + 1
            continue
        except Exception as error:  # noqa: BLE001 - 실패해도 나머지를 계속 받는다
            result.failed += 1
            name = type(error).__name__
            result.errors[name] = result.errors.get(name, 0) + 1
            continue

        temp = destination.with_suffix(".webp.tmp")
        temp.write_bytes(converted)
        temp.replace(destination)
        result.saved += 1
        result.bytes_written += len(converted)

        if result.saved % 50 == 0:
            print(
                f"  [{shop}] {index}/{len(targets)} 저장 {result.saved} "
                f"({result.bytes_written/1024/1024:.1f}MB)",
                flush=True,
            )

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Mirror product images once")
    parser.add_argument("--shops", default="", help="쉼표로 구분한 매장 id. 기본은 전체")
    parser.add_argument("--output", default="data", help="원본 데이터 디렉터리")
    parser.add_argument("--images", default="public/images", help="이미지 저장 디렉터리")
    parser.add_argument("--delay", type=float, default=0.4, help="호스트별 요청 간격(초)")
    parser.add_argument("--force", action="store_true", help="이미 있는 파일도 다시 받는다")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    data_root = (project_root / args.output).resolve()
    images_root = (project_root / args.images).resolve()

    available = sorted(p.stem for p in (data_root / "shops").glob("*.json"))
    selected = [s.strip() for s in args.shops.split(",") if s.strip()] or available
    missing = [s for s in selected if s not in available]
    if missing:
        print(f"알 수 없는 매장: {', '.join(missing)}", flush=True)
        return 1

    client = HttpClient(delay_seconds=args.delay)
    started = time.monotonic()
    results: List[MirrorResult] = []

    for shop in selected:
        products = _load_products(data_root, shop)
        print(f"\n=== {shop} ({len(products)}개) ===", flush=True)
        results.append(mirror_shop(client, shop, products, images_root, args.force))

    print("\n" + "=" * 62)
    print(f"{'매장':<11}{'저장':>7}{'건너뜀':>8}{'실패':>6}{'용량':>10}")
    for row in results:
        print(
            f"{row.shop:<11}{row.saved:>7}{row.skipped:>8}{row.failed:>6}"
            f"{row.bytes_written/1024/1024:>9.1f}M"
        )
    total_saved = sum(r.saved for r in results)
    total_bytes = sum(r.bytes_written for r in results)
    total_failed = sum(r.failed for r in results)
    print("-" * 62)
    print(
        f"{'합계':<11}{total_saved:>7}{sum(r.skipped for r in results):>8}"
        f"{total_failed:>6}{total_bytes/1024/1024:>9.1f}M"
    )
    print(f"소요 {(time.monotonic()-started)/60:.1f}분")

    for row in results:
        if row.errors:
            print(f"  {row.shop} 오류: {row.errors}")

    # 한 매장이라도 전부 실패하면 문제로 본다.
    for row in results:
        if row.saved == 0 and row.skipped == 0 and row.failed > 0:
            print(f"\n{row.shop}: 한 장도 저장하지 못했습니다.", flush=True)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
