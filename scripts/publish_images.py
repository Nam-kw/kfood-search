"""한 매장의 `pending` 이미지를 R2 에 올리고 `active` 로 바꾼다.

수동 실행 도구다. 자동 파이프라인이 아니다. canary 공개까지는 사람이
매장을 골라 한 번씩 돌린다.

`wrangler` 를 쓰는 이유는 새 의존성이 없어서다. `boto3` 는 4,794개를 한 번에
올릴 때 필요해지지만, hmart 215개는 이걸로 충분하다.

**`--remote` 가 없으면 wrangler 4 는 로컬 Miniflare 에만 저장하고 실패하지도
않는다.** 올렸다고 착각하게 된다. 그래서 매 호출에 붙인다.

실행:
    .venv/bin/python scripts/publish_images.py --shop hmart
    .venv/bin/python scripts/publish_images.py --shop hmart --dry-run
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper import image_manifest as im  # noqa: E402
from scraper import image_runner  # noqa: E402
from scraper.image_bootstrap import local_object_reader  # noqa: E402

# npx 는 호출마다 패키지를 다시 해석해 몇 초씩 든다. 215개 × 2회면 그것만으로
# 한 시간이 넘는다. 설치된 바이너리를 직접 부른다.
WRANGLER = ROOT / "node_modules" / ".bin" / "wrangler"

BUCKET = "korea-in-uae-images"
CACHE_CONTROL = "public,max-age=31536000,immutable"


class WranglerStore:
    """R2 어댑터. `object_key` 하나를 다루는 최소 인터페이스만 노출한다."""

    def __init__(self, bucket: str = BUCKET, dry_run: bool = False) -> None:
        self.bucket = bucket
        self.dry_run = dry_run
        self.put_count = 0

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(WRANGLER), *args, "--remote"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def put(self, object_key: str, body: bytes) -> None:
        if self.dry_run:
            self.put_count += 1
            return
        with tempfile.NamedTemporaryFile(suffix=".webp", delete=False) as handle:
            handle.write(body)
            temp = handle.name
        try:
            result = self._run(
                "r2", "object", "put", f"{self.bucket}/{object_key}",
                f"--file={temp}",
                "--content-type=image/webp",
                f"--cache-control={CACHE_CONTROL}",
            )
            if result.returncode != 0:
                raise RuntimeError(f"업로드 실패 {object_key}: {result.stderr[-400:]}")
            self.put_count += 1
        finally:
            Path(temp).unlink(missing_ok=True)

    def head(self, object_key: str) -> bool:
        """올라간 것이 실제로 있는지 원격에서 확인한다.

        업로드 성공 응답만 믿지 않는다. 없는 주소를 카드에 내보내면 404 다.
        """
        if self.dry_run:
            return True
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "probe"
            result = self._run(
                "r2", "object", "get", f"{self.bucket}/{object_key}",
                f"--file={target}",
            )
            return result.returncode == 0 and target.exists() and target.stat().st_size > 0

    def delete(self, object_key: str) -> None:
        """없는 객체를 지워도 성공으로 다룬다. 재실행이 거기서 멈추면 안 된다."""
        if self.dry_run:
            return
        self._run("r2", "object", "delete", f"{self.bucket}/{object_key}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish one shop's images to R2")
    parser.add_argument("--shop", required=True)
    parser.add_argument("--data", default="data")
    parser.add_argument("--images", default="public/images")
    parser.add_argument("--dry-run", action="store_true", help="올리지 않고 셈만 한다")
    args = parser.parse_args()

    data_root = (ROOT / args.data).resolve()
    images_root = (ROOT / args.images).resolve()
    manifest_path = data_root / "image-manifest.json"

    manifest, _ = im.load(manifest_path)
    pending = [
        rid
        for rid, item in manifest["items"].items()
        if rid.startswith(f"{args.shop}:") and item.get("publication_status") == im.PENDING
    ]
    objects = {manifest["items"][rid]["object_key"] for rid in pending}
    print(f"{args.shop}: pending {len(pending)}개, 고유 객체 {len(objects)}개")
    if args.dry_run:
        return 0

    store = WranglerStore()
    reader = local_object_reader(images_root, data_root, args.shop)
    outcome = image_runner.publish_shop(manifest_path, args.shop, store, reader)

    print(
        f"\n업로드 {outcome.uploaded}  이미완료 {outcome.already_active}  "
        f"차단건너뜀 {outcome.skipped_blocked}  비활성건너뜀 {outcome.skipped_disabled}\n"
        f"HEAD실패 {outcome.head_failed}  경합 {outcome.conflicts}  "
        f"폐기 {outcome.superseded}  차단후삭제 {outcome.deleted_after_block}"
    )
    for note in outcome.notes:
        print(f"  {note}")

    return 1 if outcome.head_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
