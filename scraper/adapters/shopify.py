from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlencode

from scraper.http import HttpClient
from scraper.localized import (
    END_EMPTY_PAGE,
    STOP_MAX_PAGES,
    STOP_REPEATED_PAGE,
    LocalizedFetch,
    clean_name,
)
from scraper.models import CollectionResult, Product
from scraper.normalize import classify_categories, normalize_gtin
from scraper.shops import ShopConfig


def _collection_index(
    config: ShopConfig,
    client: HttpClient,
    warnings: List[str],
) -> Tuple[Dict[str, Set[str]], bool]:
    """`({상품 id: 컬렉션 제목들}, 전부 돌았는가)`.

    **실패해도 상품 수집을 막지 않는다.** 대신 두 번째 값으로 완전성을 알린다.

    빈 결과를 그냥 돌려주면 호출자가 "확인했는데 컬렉션이 없다" 로 오해한다.
    그러면 `unknown` 과 `checked-empty` 를 나누려던 계약이 실패 경로에서
    무너진다. 컬렉션 하나만 깨져도 부분 결과가 완전한 값처럼 저장된다.

    asaks 는 상품 250개 표본 중 201개가 `product_type`·`tags` 둘 다 비어 있다.
    그 매장에서 유일하게 남은 분류 신호가 컬렉션이다.

    shinsunmi 에서 카테고리 링크 하나가 404 라 989개 수집이 통째로 실패한 적이
    있다. 같은 실수를 하지 않는다 — 여기서 실패하면 경고만 남기고 넘어간다.
    """
    index: Dict[str, Set[str]] = {}
    try:
        collections = client.get(f"{config.base_url}/collections.json?limit=250").json().get(
            "collections", []
        )
    except Exception as error:  # noqa: BLE001
        warnings.append(
            f"collections.json failed: {config.base_url}/collections.json?limit=250 "
            f"({type(error).__name__})"
        )
        return index, False

    failures: List[str] = []
    for collection in collections:
        handle = collection.get("handle")
        title = (collection.get("title") or "").strip()
        if not handle or not title:
            continue
        for page in range(1, 51):
            url = f"{config.base_url}/collections/{handle}/products.json?limit=250&page={page}"
            try:
                items = client.get(url).json().get("products", [])
            except Exception as error:  # noqa: BLE001
                # 어느 페이지가 깨졌는지 바로 재현할 수 있게 URL 을 그대로 남긴다.
                # handle 만 남기면 페이지 번호를 잃어 다시 찾아야 한다.
                failures.append(f"{url} ({type(error).__name__})")
                break
            if not items:
                break
            for item in items:
                index.setdefault(str(item["id"]), set()).add(title)
    if failures:
        warnings.append(f"{len(failures)} collection pages failed: {', '.join(failures)}")
        return index, False
    warnings.append(f"collections {len(collections)} indexed for {len(index)} products")
    return index, True


def collect(
    config: ShopConfig,
    client: HttpClient,
    category_definitions: list,
    max_pages: int = 100,
) -> CollectionResult:
    products: List[Product] = []
    products_by_record_id: Dict[str, Product] = {}
    ignored_duplicate_count = 0
    ignored_duplicate_ids: Set[str] = set()
    page_count = 0
    warnings: List[str] = []
    collection_index, collections_complete = _collection_index(config, client, warnings)
    seen_product_ids: Set[str] = set()

    for page in range(1, max_pages + 1):
        query = urlencode({"limit": 250, "page": page})
        payload = client.get(f"{config.base_url}/products.json?{query}").json()
        source_products = payload.get("products", [])
        if not source_products:
            break
        page_count += 1

        for source in source_products:
            # **기존 그대로 둔다.** 이 필드는 분류기가 지금 소비하는 라이브
            # 전선이다. 내용을 바꾸면 다음 일일 수집에서 실제 카테고리가
            # 바뀐다. tags 의 `New` 오염 제거와 collections 반영은 새 분류기를
            # 만들어 dry-run 으로 검증한 뒤에 할 일이다.
            source_categories = [
                value
                for value in [source.get("product_type"), *source.get("tags", [])]
                if value
            ]
            # 원본 신호는 따로 나눠 담는다. 확인했는데 비어 있었다는 것도
            # 기록으로 남는다 — 필드가 없는 것(미수집)과 다르다.
            product_type = str(source.get("product_type") or "")
            tags = [str(tag) for tag in (source.get("tags") or [])]
            # 한 번이라도 실패했으면 이 실행의 결과를 믿을 수 없다. 부분 결과를
            # 완전한 값처럼 저장하지 않는다. 다음 수집이 성공하면 채워진다.
            collections = (
                sorted(collection_index.get(str(source["id"]), set()))
                if collections_complete
                else None
            )
            seen_product_ids.add(str(source["id"]))
            for variant in source.get("variants", []):
                variant_name = variant.get("title")
                if variant_name == "Default Title":
                    variant_name = None
                display_name = source.get("title", "").strip()
                search_name = " ".join(filter(None, [display_name, variant_name]))
                price = _positive_float(variant.get("price"))
                compare_at = _positive_float(variant.get("compare_at_price"))
                url = f"{config.base_url}/products/{source['handle']}?variant={variant['id']}"
                product = Product(
                    source_product_id=str(source["id"]),
                    source_variant_id=str(variant["id"]),
                    variant_name=variant_name,
                    name_raw=display_name,
                    name_clean=display_name,
                    price=price,
                    compare_at_price=compare_at,
                    availability="in_stock" if variant.get("available") else "out_of_stock",
                    url=url,
                    source_image_url=_variant_image_url(source, variant),
                    source_categories=source_categories,
                    source_product_type=product_type,
                    source_tags=tags,
                    source_collections=collections,
                    category_ids=classify_categories(
                        search_name, source_categories, category_definitions, shop=config.id
                    ),
                    gtin_candidate=normalize_gtin(variant.get("barcode") or variant.get("sku")),
                    price_status="valid" if price is not None else "missing",
                )
                record_id = product.record_id(config.id)
                existing = products_by_record_id.get(record_id)
                if existing is not None and existing.to_dict() == product.to_dict():
                    # Shopify의 숫자 page pagination은 수집 도중 상품이 추가·수정되면
                    # 페이지 경계가 움직여 같은 상품을 다음 페이지에서 다시 줄 수 있다.
                    # 완전히 같은 행만 무해한 반복으로 보고 한 번만 저장한다. 같은 ID인데
                    # 가격·재고 등 내용이 다르면 아래 validation이 계속 실패하게 둔다.
                    ignored_duplicate_count += 1
                    ignored_duplicate_ids.add(record_id)
                    continue
                products_by_record_id.setdefault(record_id, product)
                products.append(product)

    if ignored_duplicate_count:
        warnings.append(
            f"ignored_exact_duplicate_rows={ignored_duplicate_count} "
            f"record_ids={','.join(sorted(ignored_duplicate_ids)[:5])}"
        )

    # 컬렉션에만 있고 products.json 에는 없는 상품. products.json 이 상품
    # 집합의 정본이므로 추가하지 않고 세기만 한다.
    collection_only = sorted(set(collection_index) - seen_product_ids)
    if collection_only:
        warnings.append(
            f"collection_only_count={len(collection_only)} ids={','.join(collection_only)}"
        )
    # 두 기준을 함께 남긴다. Shopify 상품 하나가 variant 수만큼 서비스 행이
    # 되므로 숫자가 다르다. asaks 는 상품 약 575개가 행 590개다. 하나만 적으면
    # 나중에 읽는 사람이 어느 쪽인지 알 수 없다.
    if collections_complete:
        rows_with_signal = sum(1 for product in products if product.source_collections)
        products_with_signal = len(set(collection_index) & seen_product_ids)
        warnings.append(
            f"source_collection_products {products_with_signal}/{len(seen_product_ids)} "
            f"rows {rows_with_signal}/{len(products)}"
        )
    else:
        warnings.append("source_collections unknown for this run (collection crawl incomplete)")

    return CollectionResult(config.id, products, len(products), page_count, warnings)


def _variant_image_url(source: dict, variant: dict) -> Optional[str]:
    """Prefer an option-specific image and fall back to the product lead image."""
    featured = variant.get("featured_image")
    if isinstance(featured, dict):
        url = _image_src(featured)
        if url:
            return url

    image_id = variant.get("image_id")
    images = source.get("images") or []
    if image_id is not None:
        for image in images:
            if isinstance(image, dict) and str(image.get("id")) == str(image_id):
                url = _image_src(image)
                if url:
                    return url

    for image in images:
        url = _image_src(image)
        if url:
            return url

    return _image_src(source.get("image"))


def _image_src(image: Any) -> Optional[str]:
    if isinstance(image, str):
        value = image.strip()
    elif isinstance(image, dict):
        value = str(image.get("src") or image.get("url") or "").strip()
    else:
        return None
    return value if value.startswith(("https://", "http://")) else None


def _positive_float(value: object) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def collect_localized_names(
    catalog_base_url: str,
    client: HttpClient,
    max_pages: int = 200,
) -> LocalizedFetch:
    """현지화 상품명만 읽는다.

    **캐논 수집기(`collect`)를 다른 base_url 로 다시 돌리지 않는다.** 여기서
    필요한 것은 상품 ID 와 제목뿐이다. 가격·재고·variant·이미지·collections 를
    다시 읽으면 어느 쪽이 정본인지 흐려지고, 요청량도 두 배가 된다.

    variant 제목은 저장하지 않는다. 다중 variant 가 있는 매장(asaks)과 다른
    언어판이 있는 매장의 교집합이 없어 쓸 데가 없다.

    실패는 한 페이지 단위로 격리한다. 3페이지가 죽어도 1·2페이지의 이름은
    쓸 수 있다. 다만 그때 상태는 `partial` 이어야 하므로 경고를 남긴다.
    """
    names: Dict[str, str] = {}
    failures: List[str] = []
    warnings: List[str] = []
    conflicts: Set[str] = set()
    page_count = 0
    seen_pages: Set[frozenset] = set()
    stop_reason = ""

    for page in range(1, max_pages + 1):
        query = urlencode({"limit": 250, "page": page})
        url = f"{catalog_base_url}/products.json?{query}"
        try:
            payload = client.get(url).json()
        except Exception as error:  # noqa: BLE001 - 종류를 경고에 남긴다
            failures.append(f"localized_page_failed {url} {type(error).__name__}")
            continue

        source_products = payload.get("products", [])
        if not isinstance(source_products, list) or not source_products:
            stop_reason = END_EMPTY_PAGE
            break
        # 같은 상품 집합이 다시 오면 페이지 파라미터가 무시되는 것이다.
        # 그대로 두면 max_pages 까지 돌면서 성공처럼 끝난다. 이 페이지는
        # 새로 읽은 것이 아니므로 페이지 수에도 세지 않는다.
        fingerprint = frozenset(str(item.get("id")) for item in source_products)
        if fingerprint in seen_pages:
            failures.append(f"localized_page_repeated {url}")
            stop_reason = STOP_REPEATED_PAGE
            break
        seen_pages.add(fingerprint)
        page_count += 1

        for source in source_products:
            product_id = str(source.get("id") or "")
            title = clean_name(source.get("title"))
            if not product_id or not title:
                continue
            if product_id in conflicts:
                # 한 번 충돌한 ID 는 뒤에 다시 나와도 받지 않는다. 받으면
                # 마지막 페이지의 값이 조용히 이기는 것과 같아진다.
                continue
            existing = names.get(product_id)
            if existing is not None and existing != title:
                # 어느 쪽이 맞는지 알 수 없다. **임의로 하나를 고르지 않는다.**
                # 먼저 온 것을 남기면 이전에 저장된 정상 이름을 덮어쓸 수 있다.
                # 이 ID 를 통째로 빼면 병합이 이전 이름을 지킨다(fail-soft).
                conflicts.add(product_id)
                names.pop(product_id, None)
                continue
            names[product_id] = title

    else:
        failures.append(f"localized_max_pages_reached {max_pages}")
        stop_reason = STOP_MAX_PAGES

    if conflicts:
        # 순회는 끝났고 이름 몇 개가 이상할 뿐이다. `failures` 에 넣으면
        # 충돌 하나로 최초 수집 전체가 막힌다.
        warnings.append(f"localized_title_conflict {len(conflicts)}")
    return LocalizedFetch(
        names=names, failures=failures, warnings=warnings,
        pages=page_count, stop_reason=stop_reason,
    )
