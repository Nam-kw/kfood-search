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
from typing import Optional, Set
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scraper import image_manifest as im  # noqa: E402
from scraper import image_runner  # noqa: E402
from scraper.image_bootstrap import local_object_reader  # noqa: E402
from scraper.indexer import IMAGE_BASE_URL  # noqa: E402

# npx 는 호출마다 패키지를 다시 해석해 몇 초씩 든다. 215개 × 2회면 그것만으로
# 한 시간이 넘는다. 설치된 바이너리를 직접 부른다.
WRANGLER = ROOT / "node_modules" / ".bin" / "wrangler"

BUCKET = "korea-in-uae-images"
CACHE_CONTROL = "public,max-age=31536000,immutable"
# (연결, 응답). 확인 한 번에 매달려 전체 실행이 서지 않게 한다.
HEAD_TIMEOUT = (5, 10)


class WranglerStore:
    """R2 어댑터. `object_key` 하나를 다루는 최소 인터페이스만 노출한다."""

    def __init__(
        self,
        bucket: str = BUCKET,
        dry_run: bool = False,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.bucket = bucket
        self.dry_run = dry_run
        self.put_count = 0
        self.session = session or requests.Session()
        # 이번 실행에서 업로드와 확인을 모두 통과한 object_key.
        #
        # 같은 사진을 여러 상품이 공유한다. asaks 는 590 rid 가 571 객체를
        # 가리켰다 — 19번은 같은 객체를 다시 올린 셈이다.
        #
        # **성공한 키만 넣는다.** 실패한 키를 캐시하면 재실행이 그것을 영영
        # 고치지 못한다.
        self.verified_keys: Set[str] = set()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(WRANGLER), *args, "--remote"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def put(self, object_key: str, body: bytes) -> None:
        if object_key in self.verified_keys:
            return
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

        예전에는 이름만 HEAD 이고 실제로는 `wrangler r2 object get` 이라
        **이미지를 통째로 다시 내려받았다.** 업로드 1건마다 wrangler 프로세스가
        두 번 뜨고 트래픽도 두 배였다. asaks 590장이 43분 걸린 원인이다.

        공개 주소에 진짜 HTTP HEAD 를 보낸다. 카드가 실제로 쓰는 경로와 같아서
        확인의 의미도 더 정확하다.
        """
        if self.dry_run:
            return True
        if object_key in self.verified_keys:
            return True

        url = f"{IMAGE_BASE_URL}/{quote(object_key, safe='/')}"
        try:
            # 리다이렉트를 따라가지 않는다. 3xx 는 그 주소에 객체가 있다는
            # 뜻이 아니다.
            response = self.session.head(url, allow_redirects=False, timeout=HEAD_TIMEOUT)
        except requests.RequestException:
            return False

        # 수백 번 부르는 경로다. 응답을 닫지 않으면 연결이 쌓인다.
        try:
            if response.status_code != 200:
                return False

            # `image/webp; charset=...` 같은 매개변수를 떼고 소문자로 비교한다.
            content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if content_type != "image/webp":
                return False

            # 빈 객체 방지. 예전 구현이 파일 크기로 지키던 계약을 그대로 잇는다.
            try:
                length = int(response.headers.get("Content-Length", "0"))
            except ValueError:
                return False
            if length <= 0:
                return False

            self.verified_keys.add(object_key)
            return True
        finally:
            response.close()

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
    parser.add_argument(
        "--limit", type=int, default=None,
        help="앞의 N개만 올린다. 속도 측정용. 나머지는 pending 으로 남아 다음 실행이 이어받는다",
    )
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
    outcome = image_runner.publish_shop(
        manifest_path, args.shop, store, reader, limit=args.limit
    )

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
