from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

from scraper import localized
from scraper.adapters import cafe24, odoo, shopify
from scraper.history import (
    append_history_events,
    build_shop_events,
    ensure_history_baseline,
)
from scraper.http import HttpClient
from scraper import classified
from scraper.categorize import Rules
from scraper.indexer import build_public_indexes
from scraper.models import CollectionResult
from scraper.normalize import classify_categories
from scraper.shops import SHOPS, ShopConfig
from scraper.validation import ValidationError, validate_result, validate_saved_shop


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def isoformat(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def collect_shop(
    config: ShopConfig,
    client: HttpClient,
    categories: list,
    max_pages: int,
) -> CollectionResult:
    if config.platform == "shopify":
        return shopify.collect(config, client, categories, max_pages=max_pages)
    if config.platform == "odoo":
        return odoo.collect(config, client, categories, max_pages=max_pages)
    if config.platform == "cafe24":
        return cafe24.collect(config, client, categories, max_pages=max_pages)
    raise RuntimeError(f"Unsupported platform: {config.platform}")


def regenerate_classified(data_root: Path, generated_at: str) -> Dict[str, Any]:
    """상품 데이터에서 분류 결과를 다시 만든다.

    **수집 뒤 공개 인덱스 생성 전에 반드시 돈다.** 빠뜨리면 새 상품이 영원히
    분류되지 않는다. 네트워크를 쓰지 않는다.
    """
    project_root = Path(__file__).resolve().parents[1]
    rules = Rules.load(project_root / "config/category_rules.json")
    shops = {
        path.stem: read_json(path, {}).get("products", [])
        for path in sorted((data_root / "shops").glob("*.json"))
    }
    payload = classified.build(shops, rules, generated_at)
    _, expected = classified.load(data_root / "classified.json")
    classified.save(data_root / "classified.json", payload, expected)
    return payload


#: 플랫폼별 현지화 이름 수집기. **fallback 을 두지 않는다.** 지원하지 않는
#: 플랫폼에 설정이 붙으면 Shopify 수집기가 엉뚱한 사이트를 읽는 대신
#: 구성 오류로 실패해야 한다.
LOCALIZED_COLLECTORS = {
    "shopify": shopify.collect_localized_names,
    "odoo": odoo.collect_localized_names,
}


def collect_localized(
    config, client, products, previous, max_pages: int
) -> Dict[str, "localized.LocaleStatus"]:
    """캐논 수집이 끝난 뒤 현지화 이름을 붙인다. `products` 를 제자리에서 고친다.

    **현지화 실패가 캐논 수집을 막지 않는다.** 가격·재고·이미지·분류 갱신은
    그대로 저장되고, 이전 한국어 이름은 fail-soft 로 보존된다. 매장의 `fresh`
    상태도 이것 때문에 내려가지 않는다. 설정 오류와 캐논 침범만 예외로 올린다.
    """
    if not config.localized_catalogs:
        return {}
    collector = LOCALIZED_COLLECTORS.get(config.platform)
    if collector is None:
        # 설정 오류는 숨기지 않는다. 현지화 실패는 fail-soft 지만 이것은
        # 사람이 잘못 적은 것이라 조용히 넘어가면 영영 모른다.
        raise RuntimeError(
            f"{config.id}: {config.platform} 플랫폼에는 현지화 수집기가 없다"
        )

    stored = (previous or {}).get("products", []) or []
    previous_urls, previous_names = localized.previous_maps(stored)
    saved_status = ((previous or {}).get("meta", {}) or {}).get("localized_names", {}) or {}
    before = list(products)
    statuses: Dict[str, localized.LocaleStatus] = {}

    for catalog in config.localized_catalogs:
        fetch = None
        error = None
        try:
            fetch = collector(catalog.base_url, client, max_pages)
        except Exception as exc:  # noqa: BLE001 - 부가 경로가 본 수집을 죽이지 않는다
            error = f"{type(exc).__name__}: {exc}"
            print(f"[{config.id}] localized {catalog.locale} 실패: {error}", flush=True)

        merged, status = localized.merge_localized(
            products,
            catalog.locale,
            fetch,
            previous_urls,
            previous_names,
            previous_status=localized.status_from_dict(saved_status.get(catalog.locale)),
            max_pages=max_pages,
            error=error,
            min_initial_coverage=catalog.min_initial_coverage,
        )
        localized.assert_canonical_unchanged(before, merged)
        products[:] = merged
        statuses[catalog.locale] = status
        print(
            f"[{config.id}] localized {catalog.locale}: {status.status} "
            f"적용 {status.applied_products}상품/{status.applied_rows}행 "
            f"보존 {status.retained_products} 누락 {status.missing_products}",
            flush=True,
        )
    return statuses


def run_collection(args: argparse.Namespace) -> int:
    project_root = Path(__file__).resolve().parents[1]
    data_root = (project_root / args.output).resolve()
    public_root = (project_root / args.public_output).resolve()
    categories = read_json(project_root / "config/categories.json", [])
    manifest_path = data_root / "manifest.json"
    manifest = read_json(manifest_path, {"schema_version": 1, "shops": {}})
    manifest.setdefault("shops", {})
    now = utc_now()
    ensure_history_baseline(data_root, isoformat(now))
    selected = parse_shop_ids(args.shops)
    client = HttpClient(delay_seconds=args.delay)
    run_results: List[Dict[str, Any]] = []
    failures = 0

    for shop_id in selected:
        config = SHOPS[shop_id]
        shop_path = data_root / "shops" / f"{shop_id}.json"
        previous = read_json(shop_path, None)
        print(f"[{shop_id}] collecting {config.name}...", flush=True)
        try:
            result = collect_shop(config, client, categories, args.max_pages)
            for product in result.products:
                product.source_categories = sorted(set(product.source_categories))
                product.category_ids = list(dict.fromkeys(product.category_ids))
            result.products.sort(key=lambda product: product.record_id(shop_id))
            validate_result(config, result, previous)
            locale_status = collect_localized(
                config, client, result.products, previous, args.max_pages
            )
            fetched_at = isoformat(now)
            payload = {
                "schema_version": 1,
                "meta": {
                    "shop": shop_id,
                    "name": config.name,
                    "platform": config.platform,
                    "currency": "AED",
                    "fetched_at": fetched_at,
                    "product_count": len(result.products),
                    "discovered_count": result.discovered_count,
                    "page_count": result.page_count,
                    "price_success_rate": round(result.price_success_rate, 6),
                    "image_count": result.image_count,
                    "image_coverage_rate": round(result.image_coverage_rate, 6),
                    "warnings": result.warnings,
                    **({"localized_names": {
                        locale: status.to_dict() for locale, status in locale_status.items()
                    }} if locale_status else {}),
                },
                "products": [product.to_dict() for product in result.products],
            }
            snapshot_written = False
            try:
                write_json(shop_path, payload)
                snapshot_written = True
                history_events = build_shop_events(
                    shop_id,
                    previous,
                    payload,
                    observed_at=fetched_at,
                    status="success",
                )
                append_history_events(data_root, history_events)
            except Exception:
                if snapshot_written:
                    if previous is None:
                        shop_path.unlink(missing_ok=True)
                    else:
                        write_json(shop_path, previous)
                raise
            manifest["shops"][shop_id] = {
                **manifest["shops"].get(shop_id, {}),
                "name": config.name,
                "last_attempt_at": fetched_at,
                "last_success_at": fetched_at,
                "status": "fresh",
                "product_count": len(result.products),
                "price_success_rate": round(result.price_success_rate, 6),
                "image_count": result.image_count,
                "image_coverage_rate": round(result.image_coverage_rate, 6),
                "last_error": None,
            }
            run_results.append(
                {
                    "shop": shop_id,
                    "ok": True,
                    "product_count": len(result.products),
                    "price_success_rate": round(result.price_success_rate, 6),
                    "image_count": result.image_count,
                    "image_coverage_rate": round(result.image_coverage_rate, 6),
                }
            )
            print(
                f"[{shop_id}] ok: {len(result.products)} products, "
                f"price {result.price_success_rate:.1%}, "
                f"images {result.image_count}/{len(result.products)} "
                f"({result.image_coverage_rate:.1%})",
                flush=True,
            )
        except Exception as error:
            failures += 1
            error_text = f"{type(error).__name__}: {error}"
            prior = manifest["shops"].get(shop_id, {})
            manifest["shops"][shop_id] = {
                **prior,
                "name": config.name,
                "last_attempt_at": isoformat(now),
                "status": freshness_status(prior.get("last_success_at"), now),
                "last_error": error_text[:1000],
            }
            run_results.append({"shop": shop_id, "ok": False, "error": error_text})
            try:
                append_history_events(
                    data_root,
                    build_shop_events(
                        shop_id,
                        previous,
                        previous,
                        observed_at=isoformat(now),
                        status="failure",
                    ),
                )
            except Exception as history_error:
                print(
                    f"[{shop_id}] failed to record history observation: {history_error}",
                    file=sys.stderr,
                    flush=True,
                )
            print(f"[{shop_id}] failed: {error_text}", file=sys.stderr, flush=True)
            if args.verbose:
                traceback.print_exc()

    for shop_id, meta in manifest["shops"].items():
        meta["status"] = freshness_status(meta.get("last_success_at"), now)
    manifest["generated_at"] = isoformat(now)
    write_json(manifest_path, manifest)

    # 순서를 지킨다: 수집 → 분류 재생성 → 공개 인덱스.
    payload = regenerate_classified(data_root, isoformat(now))
    counts = classified.stats(payload)
    print(f"classified: {counts['applied']}/{counts['total']} applied "
          f"(high {counts.get('high', 0)} · medium {counts.get('medium', 0)} · "
          f"low {counts.get('low', 0)} · review {counts.get('review', 0)})", flush=True)
    index_stats = build_public_indexes(data_root, public_root, args.beta_categories, _site_root(args))
    run_payload = {
        "started_at": isoformat(now),
        "shops": run_results,
        "index": index_stats,
        "success_count": len(selected) - failures,
        "failure_count": failures,
    }
    run_name = now.strftime("%Y-%m-%dT%H%M%SZ.json")
    write_json(data_root / "runs" / run_name, run_payload)
    print(
        f"index: {index_stats['item_count']} items, {index_stats['gzip_bytes']} gzip bytes",
        flush=True,
    )
    return 2 if failures else 0


def _site_root(args: argparse.Namespace) -> Path | None:
    """정적 가격표·사이트맵을 쓸 곳. 옵션이 없는 호출(테스트 등)은 만들지 않는다."""
    site_output = getattr(args, "site_output", None)
    if not site_output:
        return None
    return (Path(__file__).resolve().parents[1] / site_output).resolve()


def run_check(args: argparse.Namespace) -> int:
    project_root = Path(__file__).resolve().parents[1]
    data_root = (project_root / args.output).resolve()
    public_root = (project_root / args.public_output).resolve()
    selected = parse_shop_ids(args.shops)
    errors = []
    for shop_id in selected:
        path = data_root / "shops" / f"{shop_id}.json"
        if not path.exists():
            errors.append(f"{shop_id}: missing {path}")
            continue
        try:
            validate_saved_shop(read_json(path, {}))
        except ValidationError as error:
            errors.append(str(error))
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    saved, _ = classified.load(data_root / "classified.json")
    if saved.get("results"):
        rules = Rules.load(project_root / "config/category_rules.json")
        shops = {
            path.stem: read_json(path, {}).get("products", [])
            for path in sorted((data_root / "shops").glob("*.json"))
        }
        fresh = classified.build(shops, rules, saved.get("generated_at", ""))
        if fresh["results"] != saved["results"]:
            print("classified.json 이 현재 상품 데이터와 어긋난다. 재생성이 빠졌다.",
                  file=sys.stderr)
            return 1
        if fresh["classifier_version"] != saved.get("classifier_version"):
            print("classifier_version 이 다르다. 재생성이 필요하다.", file=sys.stderr)
            return 1

    stats = build_public_indexes(data_root, public_root, args.beta_categories, _site_root(args))
    print(f"check ok: {stats['item_count']} items, {stats['gzip_bytes']} gzip bytes")
    return 0


def run_reclassify(args: argparse.Namespace) -> int:
    project_root = Path(__file__).resolve().parents[1]
    data_root = (project_root / args.output).resolve()
    public_root = (project_root / args.public_output).resolve()
    definitions = read_json(project_root / "config/categories.json", [])
    changed = 0
    for path in sorted((data_root / "shops").glob("*.json")):
        payload = read_json(path, {})
        original_products = payload.get("products", [])
        dirty = False
        for product in original_products:
            canonical_sources = sorted(set(product.get("source_categories", [])))
            if canonical_sources != product.get("source_categories", []):
                product["source_categories"] = canonical_sources
                dirty = True
            categories = classify_categories(
                product.get("name_clean") or product.get("name_raw", ""),
                canonical_sources,
                definitions,
                shop=payload.get("meta", {}).get("shop"),
            )
            if categories != product.get("category_ids"):
                product["category_ids"] = categories
                changed += 1
                dirty = True
        ordered_products = sorted(
            original_products,
            key=lambda product: raw_record_id(payload.get("meta", {}).get("shop", ""), product),
        )
        if ordered_products != original_products:
            payload["products"] = ordered_products
            dirty = True
        if dirty:
            write_json(path, payload)
    stats = build_public_indexes(data_root, public_root, site_root=_site_root(args))
    print(
        f"reclassified {changed} records; index {stats['item_count']} items, "
        f"{stats['gzip_bytes']} gzip bytes"
    )
    return 0


def run_history_bootstrap(args: argparse.Namespace) -> int:
    project_root = Path(__file__).resolve().parents[1]
    data_root = (project_root / args.output).resolve()
    result = ensure_history_baseline(data_root, isoformat(utc_now()))
    action = "created" if result["created"] else "already exists"
    print(
        f"history baseline {action}: {result['product_count']} products, "
        f"{result['shop_count']} shops"
    )
    return 0


def freshness_status(last_success_at: Any, now: datetime) -> str:
    if not last_success_at:
        return "unavailable"
    try:
        parsed = datetime.fromisoformat(str(last_success_at).replace("Z", "+00:00"))
    except ValueError:
        return "unavailable"
    age_hours = (now - parsed).total_seconds() / 3600
    if age_hours <= 36:
        return "fresh"
    if age_hours < 24 * 7:
        return "stale"
    return "unavailable"


def parse_shop_ids(raw: str) -> List[str]:
    if not raw:
        return list(SHOPS)
    selected = [item.strip() for item in raw.split(",") if item.strip()]
    unknown = sorted(set(selected) - set(SHOPS))
    if unknown:
        raise SystemExit(f"Unknown shops: {', '.join(unknown)}")
    return selected


def raw_record_id(shop: str, product: Dict[str, Any]) -> str:
    variant = product.get("source_variant_id") or "_"
    return f"{shop}:{product.get('source_product_id')}:{variant}"


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temp.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect UAE Korean grocery catalogues")
    parser.add_argument("--shops", default="", help="comma-separated shop ids; default is all")
    parser.add_argument("--output", default="data", help="data directory relative to project root")
    parser.add_argument(
        "--public-output",
        default="public/data",
        help="browser index directory relative to project root",
    )
    parser.add_argument(
        "--site-output",
        default="",
        help="site root for static price pages, sitemap.xml, robots.txt and llms.txt "
        "(e.g. public); empty skips them",
    )
    parser.add_argument("--delay", type=float, default=1.0, help="seconds between requests per host")
    parser.add_argument("--max-pages", type=int, default=200)
    parser.add_argument("--check", action="store_true", help="validate saved data without network")
    parser.add_argument(
        "--reclassify",
        action="store_true",
        help="rebuild category assignments and public indexes without network",
    )
    parser.add_argument(
        "--bootstrap-history",
        action="store_true",
        help="create the immutable price-history baseline from saved shop files",
    )
    parser.add_argument(
        "--beta-categories",
        action="store_true",
        help="공개 인덱스에 신규 15종 분류를 쓴다. 기본은 기존 분류(꺼짐)",
    )
    parser.add_argument("--verbose", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.check:
        return run_check(args)
    if args.reclassify:
        return run_reclassify(args)
    if args.bootstrap_history:
        return run_history_bootstrap(args)
    return run_collection(args)


if __name__ == "__main__":
    raise SystemExit(main())
