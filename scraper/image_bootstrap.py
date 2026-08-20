"""이미 받아둔 로컬 이미지를 manifest 초안으로 옮긴다. **네트워크를 쓰지 않는다.**

manifest 는 비어 있는데 `public/images/` 에는 4,840장이 이미 있다. 새 수집기가
"manifest 에 없으면 다운로드" 로 동작하면 그 4,840장을 전부 다시 받는다.
40분이 걸리고 매장 서버에도 부담이다. 그래서 전용 경로를 따로 둔다.

**업로드하지 않는다.** 초안까지만 만들고 `publication_status = pending` 으로
남긴다. 실제 업로드는 `image_runner.publish_shop` 이 매장 단위로 한다.
그래야 "전량 업로드" 와 "매장별 단계 공개" 가 충돌하지 않는다.

`etag`·`last_modified` 는 여기서 알 수 없다. `None` 으로 둔다. HEAD 로 채우면
**어제 받은 이미지에 오늘 서버의 validator 가 붙어**, 그 사이 사진이 바뀌었어도
이후 계속 304 가 와서 변경을 영영 놓친다.

실행:
    .venv/bin/python -m scraper.image_bootstrap --shops hmart
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from scraper import image_manifest as manifest_module
from scraper.image_fetch import normalize_source_key


@dataclass
class BootstrapResult:
    shop: str
    recorded: int = 0
    already_known: int = 0
    missing_local: int = 0
    unique_objects: set = field(default_factory=set)


def _products(data_root: Path, shop: str) -> List[Dict[str, Any]]:
    path = data_root / "shops" / f"{shop}.json"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return json.load(handle).get("products", [])


def bootstrap_shop(
    manifest: Dict[str, Any],
    shop: str,
    data_root: Path,
    images_root: Path,
) -> BootstrapResult:
    result = BootstrapResult(shop=shop)

    for product in _products(data_root, shop):
        source_url = product.get("source_image_url")
        if not source_url:
            continue

        product_id = str(product.get("source_product_id"))
        variant = product.get("source_variant_id") or "_"
        rid = f"{shop}:{product_id}:{variant}"

        # 이미 아는 rid 는 건너뛴다. bootstrap 은 초안을 만드는 일이지
        # 기존 상태를 되돌리는 일이 아니다.
        if rid in manifest["items"]:
            result.already_known += 1
            continue

        local = images_root / shop / f"{product_id}.webp"
        if not local.exists():
            result.missing_local += 1
            continue

        payload = local.read_bytes()
        content_hash = hashlib.sha256(payload).hexdigest()
        manifest_module.record_pending(
            manifest,
            rid,
            shop=shop,
            source_key=normalize_source_key(source_url),
            content_hash=content_hash,
            width=0,  # 로컬 파일에서 굳이 열지 않는다. 카드가 쓰지 않는 값이다
            height=0,
            etag=None,
            last_modified=None,
        )
        result.recorded += 1
        result.unique_objects.add(content_hash)

    return result


def local_object_reader(images_root: Path, data_root: Path, shop: str):
    """`object_key` → 로컬 파일 바이트. 실행기에 넘긴다.

    키가 content hash 라 파일명(상품 ID)과 다르다. 매장 디렉터리를 한 번
    훑어 해시→경로를 만들어 둔다.
    """
    by_hash: Dict[str, Path] = {}
    for path in sorted((images_root / shop).glob("*.webp")):
        by_hash.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), path)

    def read(object_key: str) -> bytes:
        content_hash = object_key.rsplit("/", 1)[-1].removesuffix(".webp")
        return by_hash[content_hash].read_bytes()

    return read


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the image manifest from local files")
    parser.add_argument("--shops", default="", help="쉼표로 구분한 매장 id. 기본은 전체")
    parser.add_argument("--output", default="data")
    parser.add_argument("--images", default="public/images")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    data_root = (root / args.output).resolve()
    images_root = (root / args.images).resolve()
    manifest_path = data_root / "image-manifest.json"

    available = sorted(p.stem for p in (data_root / "shops").glob("*.json"))
    selected = [s.strip() for s in args.shops.split(",") if s.strip()] or available

    manifest, token = manifest_module.load(manifest_path)
    results = [bootstrap_shop(manifest, shop, data_root, images_root) for shop in selected]
    manifest_module.save(manifest_path, manifest, expected=token)

    print(f"{'매장':<11}{'기록':>7}{'기존':>7}{'로컬없음':>9}{'고유객체':>9}")
    for row in results:
        print(
            f"{row.shop:<11}{row.recorded:>7}{row.already_known:>7}"
            f"{row.missing_local:>9}{len(row.unique_objects):>9}"
        )
    print(f"\n{manifest_path} 에 저장했다. 업로드는 image_runner 가 한다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
