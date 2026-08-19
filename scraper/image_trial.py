"""상품 이미지 시험 변환 — 규모를 재기 위한 일회성 측정 스크립트.

프로덕션 파이프라인이 아니다. 매장별로 표본을 받아 카드 크기 WebP 로 바꾼 뒤
실제 용량·화질·소요 시간을 재고, 전체 규모를 추정한다.

측정 결과로 정할 것:
  - 총 저장 용량 → R2 가 필요한지
  - 1회 전량 수집 시간 → 한 번에 할지 나눌지
  - 매장별 품질 편차 → 어느 매장부터 공개할지
  - 480px 가 적절한지

이미지를 공개하지 않는다. 변환 결과물은 임시 디렉터리에 두고 측정 후 버린다.

실행:
    .venv/bin/python -m scraper.image_trial --sample 100
    .venv/bin/python -m scraper.image_trial --sample 20 --shops hmart,onemart
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from PIL import Image

from scraper.http import HttpClient, RobotsDeniedError

# 카드에 쓰는 가로 크기. 원본이 이보다 작으면 확대하지 않는다.
CARD_WIDTH = 480
WEBP_QUALITY = 80

# 이 크기보다 작은 원본은 placeholder 나 아이콘일 가능성이 높다.
PLACEHOLDER_MAX_PIXELS = 120 * 120


@dataclass
class ShopResult:
    shop: str
    attempted: int = 0
    failed: int = 0
    errors: Dict[str, int] = field(default_factory=dict)
    original_bytes: List[int] = field(default_factory=list)
    converted_bytes: List[int] = field(default_factory=list)
    widths: List[int] = field(default_factory=list)
    heights: List[int] = field(default_factory=list)
    download_seconds: List[float] = field(default_factory=list)
    content_hashes: List[str] = field(default_factory=list)
    transparent: int = 0
    smaller_than_card: int = 0
    placeholder_like: int = 0
    hosts: Dict[str, int] = field(default_factory=dict)

    @property
    def succeeded(self) -> int:
        return self.attempted - self.failed


def _median(values: List[float]) -> float:
    return statistics.median(values) if values else 0.0


def _load_products(data_root: Path, shop: str) -> List[Dict[str, Any]]:
    path = data_root / "shops" / f"{shop}.json"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    return payload.get("products", [])


def _convert(raw: bytes) -> tuple[bytes, int, int, bool]:
    """원본 바이트를 카드 크기 WebP 로 바꾸고 (변환본, 폭, 높이, 투명여부) 를 돌려준다."""
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        width, height = image.size
        transparent = image.mode in ("RGBA", "LA", "P") and "transparency" in image.info
        if image.mode == "RGBA" or transparent:
            converted = image.convert("RGBA")
        else:
            converted = image.convert("RGB")

        # 원본이 카드보다 작으면 확대하지 않는다. 늘리면 화질만 나빠진다.
        if width > CARD_WIDTH:
            ratio = CARD_WIDTH / width
            converted = converted.resize(
                (CARD_WIDTH, max(1, round(height * ratio))), Image.LANCZOS
            )

        buffer = io.BytesIO()
        converted.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=6)
        return buffer.getvalue(), width, height, transparent


def run_shop(
    client: HttpClient,
    shop: str,
    products: List[Dict[str, Any]],
    sample_size: int,
    rng: random.Random,
) -> ShopResult:
    result = ShopResult(shop=shop)
    with_images = [p for p in products if p.get("source_image_url")]
    sample = rng.sample(with_images, min(sample_size, len(with_images)))

    for product in sample:
        url = product["source_image_url"]
        result.attempted += 1
        host = urlparse(url).netloc
        result.hosts[host] = result.hosts.get(host, 0) + 1

        try:
            started = time.monotonic()
            response = client.get(url)
            result.download_seconds.append(time.monotonic() - started)
            raw = response.content
        except RobotsDeniedError:
            result.failed += 1
            result.errors["robots"] = result.errors.get("robots", 0) + 1
            continue
        except Exception as error:  # noqa: BLE001 - 측정 목적이라 유형만 센다
            result.failed += 1
            name = type(error).__name__
            result.errors[name] = result.errors.get(name, 0) + 1
            continue

        try:
            converted, width, height, transparent = _convert(raw)
        except Exception as error:  # noqa: BLE001
            result.failed += 1
            name = f"convert:{type(error).__name__}"
            result.errors[name] = result.errors.get(name, 0) + 1
            continue

        result.original_bytes.append(len(raw))
        result.converted_bytes.append(len(converted))
        result.widths.append(width)
        result.heights.append(height)
        result.content_hashes.append(hashlib.sha256(raw).hexdigest())
        if transparent:
            result.transparent += 1
        if width < CARD_WIDTH:
            result.smaller_than_card += 1
        if width * height <= PLACEHOLDER_MAX_PIXELS:
            result.placeholder_like += 1

        print(
            f"  [{shop}] {result.attempted}/{len(sample)} "
            f"{len(raw)/1024:.0f}KB → {len(converted)/1024:.0f}KB  {width}x{height}",
            flush=True,
        )

    return result


def summarise(result: ShopResult, total_products: int) -> Dict[str, Any]:
    unique_hashes = len(set(result.content_hashes))
    duplicate_rate = (
        1 - unique_hashes / len(result.content_hashes) if result.content_hashes else 0.0
    )
    median_converted = _median(result.converted_bytes)
    median_download = _median(result.download_seconds)
    return {
        "shop": result.shop,
        "total_products": total_products,
        "attempted": result.attempted,
        "succeeded": result.succeeded,
        "failure_rate": result.failed / result.attempted if result.attempted else 0.0,
        "errors": result.errors,
        "hosts": result.hosts,
        "original_median_kb": _median(result.original_bytes) / 1024,
        "converted_median_kb": median_converted / 1024,
        "converted_max_kb": (max(result.converted_bytes) if result.converted_bytes else 0) / 1024,
        "width_median": _median([float(w) for w in result.widths]),
        "smaller_than_card_rate": (
            result.smaller_than_card / result.succeeded if result.succeeded else 0.0
        ),
        "transparent_rate": result.transparent / result.succeeded if result.succeeded else 0.0,
        "placeholder_like_rate": (
            result.placeholder_like / result.succeeded if result.succeeded else 0.0
        ),
        "duplicate_rate": duplicate_rate,
        "download_median_seconds": median_download,
        # 표본에서 전체로 넓힌 추정. 계산식을 그대로 드러낸다.
        "estimated_total_mb": median_converted * total_products / 1024 / 1024,
        "estimated_download_minutes": median_download * total_products / 60,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure product image conversion cost")
    parser.add_argument("--sample", type=int, default=100, help="매장별 표본 수")
    parser.add_argument("--shops", default="", help="쉼표로 구분한 매장 id. 기본은 전체")
    parser.add_argument("--output", default="data", help="원본 데이터 디렉터리")
    parser.add_argument("--delay", type=float, default=1.0, help="호스트별 요청 간격(초)")
    parser.add_argument("--seed", type=int, default=20260819, help="표본 추출 시드")
    parser.add_argument("--json", default="", help="요약을 JSON 으로 저장할 경로")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    data_root = (project_root / args.output).resolve()

    available = sorted(p.stem for p in (data_root / "shops").glob("*.json"))
    selected = [s.strip() for s in args.shops.split(",") if s.strip()] or available
    missing = [s for s in selected if s not in available]
    if missing:
        print(f"알 수 없는 매장: {', '.join(missing)}", flush=True)
        return 1

    client = HttpClient(delay_seconds=args.delay)
    rng = random.Random(args.seed)
    summaries: List[Dict[str, Any]] = []

    for shop in selected:
        products = _load_products(data_root, shop)
        print(f"\n=== {shop} ({len(products)}개 중 {args.sample}장 표본) ===", flush=True)
        result = run_shop(client, shop, products, args.sample, rng)
        summaries.append(summarise(result, len(products)))

    print("\n" + "=" * 78)
    header = (
        f"{'매장':<11}{'표본':>5}{'실패':>5}"
        f"{'원본중앙':>9}{'변환중앙':>9}{'변환최대':>9}"
        f"{'폭중앙':>7}{'480미만':>8}{'중복':>6}{'받기':>7}"
    )
    print(header)
    for row in summaries:
        print(
            f"{row['shop']:<11}{row['attempted']:>5}{row['failure_rate']*100:>4.0f}%"
            f"{row['original_median_kb']:>8.0f}K{row['converted_median_kb']:>8.0f}K"
            f"{row['converted_max_kb']:>8.0f}K{row['width_median']:>7.0f}"
            f"{row['smaller_than_card_rate']*100:>7.0f}%{row['duplicate_rate']*100:>5.0f}%"
            f"{row['download_median_seconds']:>6.2f}s"
        )

    total_mb = sum(r["estimated_total_mb"] for r in summaries)
    total_minutes = sum(r["estimated_download_minutes"] for r in summaries)
    total_products = sum(r["total_products"] for r in summaries)
    print("-" * 78)
    print(f"전체 추정 (표본 중앙값 × 매장 상품 수)")
    print(f"  상품 {total_products:,}개 · 저장 {total_mb:,.0f} MB · 직렬 수집 {total_minutes:,.0f}분")
    print(f"  동시 4개로 받으면 약 {total_minutes/4:,.0f}분")

    if args.json:
        path = (project_root / args.json).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(
                {
                    "card_width": CARD_WIDTH,
                    "webp_quality": WEBP_QUALITY,
                    "sample_size": args.sample,
                    "seed": args.seed,
                    "shops": summaries,
                    "estimated_total_mb": total_mb,
                    "estimated_download_minutes": total_minutes,
                },
                handle,
                ensure_ascii=False,
                indent=2,
            )
        print(f"\n요약 저장: {path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
