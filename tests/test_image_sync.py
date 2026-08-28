"""일일 수집과 이미지 공개 사이의 자동 동기화 계약을 고정한다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from scraper import image_manifest as im
from scraper.image_fetch import FetchedImage, ImageRejected, normalize_source_key
from scraper.image_sync import plan_shop, successful_collection_shops, sync_shop

ROOT = Path(__file__).resolve().parents[1]


class FakeFetcher:
    def __init__(self, responses: Dict[str, object]) -> None:
        self.responses = responses
        self.calls: List[str] = []

    def fetch(
        self,
        url: str,
        *,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
    ) -> Optional[FetchedImage]:
        self.calls.append(url)
        response = self.responses[url]
        if isinstance(response, Exception):
            raise response
        return response  # type: ignore[return-value]


class FakeStore:
    def __init__(self, head_ok: bool = True) -> None:
        self.objects: Dict[str, bytes] = {}
        self.puts: List[str] = []
        self.head_ok = head_ok

    def put(self, object_key: str, body: bytes) -> None:
        self.puts.append(object_key)
        self.objects[object_key] = body

    def head(self, object_key: str) -> bool:
        return self.head_ok and object_key in self.objects

    def delete(self, object_key: str) -> None:
        self.objects.pop(object_key, None)


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def product(source_id: str, url: Optional[str], variant: Optional[str] = None) -> dict:
    return {
        "source_product_id": source_id,
        "source_variant_id": variant,
        "source_image_url": url,
    }


def fetched(url: str, content_hash: str = "new") -> FetchedImage:
    return FetchedImage(
        normalized_source_key=normalize_source_key(url),
        content_hash=content_hash,
        converted=f"body:{content_hash}".encode(),
        width=560,
        height=420,
        etag='"etag"',
        last_modified=None,
        source_content_type="image/jpeg",
    )


def seed_data(tmp_path: Path, products: List[dict], manifest: Optional[dict] = None) -> Path:
    data_root = tmp_path / "data"
    write_json(data_root / "shops" / "hmart.json", {"products": products})
    im.save(data_root / "image-manifest.json", manifest or im.empty())
    return data_root


def activate(manifest: dict, rid: str, url: str, content_hash: str = "old") -> None:
    im.record_pending(
        manifest,
        rid,
        shop="hmart",
        source_key=normalize_source_key(url),
        content_hash=content_hash,
        width=100,
        height=100,
    )
    im.mark_active(manifest, rid, f"images/hmart/{content_hash}.webp")


def test_only_shops_that_succeeded_in_this_collection_are_selected(tmp_path) -> None:
    generated_at = "2026-08-28T10:00:00Z"
    write_json(
        tmp_path / "manifest.json",
        {
            "generated_at": generated_at,
            "shops": {
                "asaks": {
                    "status": "fresh",
                    "last_attempt_at": generated_at,
                    "last_success_at": generated_at,
                },
                "hmart": {
                    "status": "failed",
                    "last_attempt_at": generated_at,
                    "last_success_at": "2026-08-27T10:00:00Z",
                },
            },
        },
    )

    assert successful_collection_shops(tmp_path) == ["asaks"]


def test_plan_detects_new_pending_and_real_url_changes_only() -> None:
    manifest = im.empty()
    activate(manifest, "hmart:same:_", "https://hmart-uae.com/same.jpg")
    activate(
        manifest,
        "hmart:query:_",
        "https://shinsunmi.ae/a.jpg?unique=old",
    )
    activate(manifest, "hmart:changed:_", "https://hmart-uae.com/old.jpg")
    im.record_pending(
        manifest,
        "hmart:pending:_",
        shop="hmart",
        source_key="https://hmart-uae.com/pending.jpg",
        content_hash="pending",
        width=100,
        height=100,
    )
    activate(manifest, "hmart:disabled:_", "https://hmart-uae.com/disabled.jpg")
    im.disable(manifest, "hmart:disabled:_", "operator")

    planned = plan_shop(
        manifest,
        "hmart",
        [
            product("same", "https://hmart-uae.com/same.jpg"),
            product("query", "https://shinsunmi.ae/a.jpg?unique=new"),
            product("changed", "https://hmart-uae.com/new.jpg"),
            product("pending", "https://hmart-uae.com/pending.jpg"),
            product("disabled", "https://hmart-uae.com/new-disabled.jpg"),
            product("new", "https://hmart-uae.com/new-product.jpg"),
            product("no-photo", None),
        ],
    )

    assert [(row.rid, row.kind) for row in planned] == [
        ("hmart:changed:_", "changed"),
        ("hmart:new:_", "new"),
        ("hmart:pending:_", "pending"),
    ]


def test_new_product_is_fetched_uploaded_and_activated(tmp_path) -> None:
    url = "https://hmart-uae.com/new.jpg"
    data_root = seed_data(tmp_path, [product("1", url)])
    store = FakeStore()

    result = sync_shop(data_root, "hmart", FakeFetcher({url: fetched(url)}), store)

    manifest, _ = im.load(data_root / "image-manifest.json")
    assert result.ok and result.uploaded == 1
    assert manifest["items"]["hmart:1:_"]["publication_status"] == im.ACTIVE
    assert store.puts == ["images/hmart/new.webp"]


def test_variants_that_share_a_source_are_fetched_once(tmp_path) -> None:
    url = "https://hmart-uae.com/shared.jpg"
    data_root = seed_data(
        tmp_path,
        [product("1", url, "red"), product("1", url, "blue")],
    )
    fetcher = FakeFetcher({url: fetched(url)})

    result = sync_shop(data_root, "hmart", fetcher, FakeStore())

    manifest, _ = im.load(data_root / "image-manifest.json")
    assert fetcher.calls == [url]
    assert result.uploaded == 2
    assert im.is_published(manifest, "hmart:1:red")
    assert im.is_published(manifest, "hmart:1:blue")


def test_changed_photo_replaces_only_after_the_new_object_exists(tmp_path) -> None:
    old_url = "https://hmart-uae.com/old.jpg"
    new_url = "https://hmart-uae.com/new.jpg"
    manifest = im.empty()
    activate(manifest, "hmart:1:_", old_url)
    data_root = seed_data(tmp_path, [product("1", new_url)], manifest)

    result = sync_shop(data_root, "hmart", FakeFetcher({new_url: fetched(new_url)}), FakeStore())

    latest, _ = im.load(data_root / "image-manifest.json")
    assert result.replaced == 1
    assert latest["items"]["hmart:1:_"]["object_key"] == "images/hmart/new.webp"
    assert latest["retired_objects"]["images/hmart/old.webp"]["reason"] == "image_replaced"


def test_changed_url_with_same_bytes_does_not_upload_again(tmp_path) -> None:
    old_url = "https://hmart-uae.com/old.jpg"
    new_url = "https://hmart-uae.com/new.jpg"
    manifest = im.empty()
    activate(manifest, "hmart:1:_", old_url, content_hash="same")
    data_root = seed_data(tmp_path, [product("1", new_url)], manifest)
    store = FakeStore()

    result = sync_shop(
        data_root,
        "hmart",
        FakeFetcher({new_url: fetched(new_url, content_hash="same")}),
        store,
    )

    latest, _ = im.load(data_root / "image-manifest.json")
    assert result.unchanged == 1 and store.puts == []
    assert latest["items"]["hmart:1:_"]["source_key"] == new_url
    assert latest["items"]["hmart:1:_"]["object_key"] == "images/hmart/same.webp"


def test_failed_replacement_keeps_the_published_photo_and_continues(tmp_path) -> None:
    first_old = "https://hmart-uae.com/old-1.jpg"
    first_new = "https://hmart-uae.com/new-1.jpg"
    second_new = "https://hmart-uae.com/new-2.jpg"
    manifest = im.empty()
    activate(manifest, "hmart:1:_", first_old)
    data_root = seed_data(
        tmp_path,
        [product("1", first_new), product("2", second_new)],
        manifest,
    )
    fetcher = FakeFetcher(
        {
            first_new: ImageRejected("http_error", "503"),
            second_new: fetched(second_new, "second"),
        }
    )

    result = sync_shop(data_root, "hmart", fetcher, FakeStore())

    latest, _ = im.load(data_root / "image-manifest.json")
    assert not result.ok and result.failed == 1 and result.uploaded == 1
    assert latest["items"]["hmart:1:_"]["object_key"] == "images/hmart/old.webp"
    assert latest["items"]["hmart:1:_"]["last_fetch_status"] == im.FETCH_ERROR
    assert im.is_published(latest, "hmart:2:_")


def test_unexpected_fetch_exception_is_isolated_too(tmp_path) -> None:
    broken = "https://hmart-uae.com/broken.jpg"
    healthy = "https://hmart-uae.com/healthy.jpg"
    data_root = seed_data(
        tmp_path,
        [product("1", broken), product("2", healthy)],
    )

    result = sync_shop(
        data_root,
        "hmart",
        FakeFetcher({broken: RuntimeError("boom"), healthy: fetched(healthy, "healthy")}),
        FakeStore(),
    )

    latest, _ = im.load(data_root / "image-manifest.json")
    assert result.failed == 1 and result.uploaded == 1
    assert im.is_published(latest, "hmart:2:_")


def test_failed_head_keeps_the_old_photo(tmp_path) -> None:
    old_url = "https://hmart-uae.com/old.jpg"
    new_url = "https://hmart-uae.com/new.jpg"
    manifest = im.empty()
    activate(manifest, "hmart:1:_", old_url)
    data_root = seed_data(tmp_path, [product("1", new_url)], manifest)

    result = sync_shop(
        data_root,
        "hmart",
        FakeFetcher({new_url: fetched(new_url)}),
        FakeStore(head_ok=False),
    )

    latest, _ = im.load(data_root / "image-manifest.json")
    assert not result.ok and result.head_failed == 1
    assert latest["items"]["hmart:1:_"]["object_key"] == "images/hmart/old.webp"


def test_daily_workflow_syncs_images_before_browser_verification() -> None:
    workflow = (ROOT / ".github/workflows/scrape.yml").read_text(encoding="utf-8")
    sync_at = workflow.index("- name: Sync new and changed product images (non-blocking)")
    rebuild_at = workflow.index("- name: Regenerate public indexes after image sync")
    browser_at = workflow.index("- name: Verify site in a real browser")

    assert sync_at < rebuild_at < browser_at
    sync_block = workflow[sync_at:rebuild_at]
    assert "continue-on-error: true" in sync_block
    assert "run: python scripts/sync_images.py" in sync_block
    assert ".venv/bin/python" not in sync_block
    assert "CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}" in sync_block
    assert "CLOUDFLARE_ACCOUNT_ID: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}" in sync_block
    assert 'install-dependencies: "false"' in workflow[browser_at:]
