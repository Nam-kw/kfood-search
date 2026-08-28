"""일일 수집에서 성공한 매장의 신규·변경 이미지를 R2에 반영한다."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper import image_manifest as im  # noqa: E402
from scraper.image_sync import (  # noqa: E402
    default_fetcher,
    plan_shop,
    products_for,
    successful_collection_shops,
    sync_shop,
)
from scripts.publish_images import WranglerStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync new and changed product images to R2")
    parser.add_argument("--shops", default="", help="쉼표로 구분한 매장 id. 기본은 이번 수집 성공 매장")
    parser.add_argument("--data", default="data")
    parser.add_argument("--dry-run", action="store_true", help="네트워크와 파일 변경 없이 대상만 센다")
    args = parser.parse_args()

    data_root = (ROOT / args.data).resolve()
    selected = [part.strip() for part in args.shops.split(",") if part.strip()] or None
    shops = successful_collection_shops(data_root, selected)
    requested = set(selected or [])
    if requested and requested != set(shops):
        skipped = sorted(requested - set(shops))
        print(f"이번 상품 수집이 성공하지 않아 건너뜀: {', '.join(skipped)}")

    if args.dry_run:
        manifest, _ = im.load(data_root / "image-manifest.json")
        total = 0
        for shop in shops:
            candidates = plan_shop(manifest, shop, products_for(data_root, shop))
            counts = {kind: sum(row.kind == kind for row in candidates) for kind in ("new", "pending", "changed")}
            total += len(candidates)
            print(
                f"{shop}: 신규 {counts['new']} · 재시도 {counts['pending']} · "
                f"주소변경 {counts['changed']}"
            )
        print(f"합계 {total}개 (파일·R2 변경 없음)")
        return 0

    fetcher = default_fetcher()
    store = WranglerStore()
    failed = False
    for shop in shops:
        row = sync_shop(data_root, shop, fetcher, store)
        failed = failed or not row.ok
        print(
            f"{shop}: 대상 {row.candidates} · 원본요청 {row.fetched_objects} · "
            f"신규 {row.uploaded} · 교체 {row.replaced} · 동일 {row.unchanged} · "
            f"실패 {row.failed} · HEAD실패 {row.head_failed} · 경합 {row.conflicts}"
        )
        for note in row.notes:
            print(f"  {note}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
