"""다국어 상품명 병합과 보존.

**어댑터는 지금 매장에서 읽은 것만 돌려준다.** 이전 저장본을 읽어 합치는
책임은 여기에 있다. 섞으면 수집기가 저장 형식을 알아야 하고, 실패했을 때
무엇을 지켜야 하는지가 어댑터마다 갈린다.

가장 중요한 계약은 **fail-soft** 다. 한국어 경로가 하루 흔들렸다고 어제까지
보이던 이름 2,500개가 통째로 영어로 돌아가면 안 된다. 그래서 "0건 수신" 을
"번역이 없다" 로 읽지 않는다.

성공처럼 보이는 실패도 잡는다. HTTP 200 과 0건만 보면 첫 페이지가 반복되거나
로그인 화면을 상품으로 파싱한 경우를 통과시킨다.

**고유 상품과 서비스 행을 절대 섞지 않는다.** 매장 응답은 상품 단위인데
저장은 variant 를 펼친 행 단위다. 한쪽으로 다른 쪽을 나누면 variant 가 많은
매장에서 정상 수집이 급감으로 오판된다(asaks 590행 / 575상품).
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from scraper.models import Product

#: 이전 확보량 대비 이 비율 아래로 떨어지면 실패로 본다. 매장이 실제로 상품을
#: 줄인 날과 구분되지 않지만, 잘못 지키는 쪽이 잘못 지우는 쪽보다 싸다.
SUSPICIOUS_DROP_RATIO = 0.5

#: 상품명 상한. 매장이 설명문을 이름 칸에 넣는 경우가 있다.
MAX_NAME_LENGTH = 300

#: 받아들이는 언어 코드. 오타나 쓰레기 키가 공개 인덱스에 실리면 안 된다.
ALLOWED_LOCALES = frozenset({"ko", "en"})

#: 끝까지 온전히 돈 것으로 인정하는 종료 사유.
END_NO_NEW_IDS = "end_no_new_ids"      # Odoo. 마지막 페이지를 무한 반복한다
END_EMPTY_PAGE = "end_empty_page"      # Shopify. 빈 배열이 온다
NORMAL_STOP_REASONS = frozenset({END_NO_NEW_IDS, END_EMPTY_PAGE})

STOP_MAX_PAGES = "max_pages"
STOP_PAGE_FAILED = "page_failed"
STOP_UNRECOGNIZED = "catalog_unrecognized"
STOP_REPEATED_PAGE = "repeated_page"

COMPLETE = "complete"
PARTIAL = "partial"
FAILED = "failed"


def clean_name(value: object) -> Optional[str]:
    """공개될 이름을 다듬는다.

    공백만 있는 문자열이 그대로 화면 이름이 되면 상품이 이름 없이 보인다.
    제어문자는 JSON 을 깨지 않지만 화면과 검색을 조용히 망가뜨린다.

    유니코드 `C*` 범주를 전부 지운다. 범위를 손으로 나열하면 방향 재정의
    문자(U+202E) 같은 `Cf` 를 놓친다. 그 문자는 화면에서 글자 순서를 뒤집는다.
    줄바꿈·탭은 지우지 않고 **공백 하나로 합친다** — 지우면 단어가 붙는다.
    """
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value)
    # 순서가 중요하다. 줄바꿈·탭은 `Cc` 라, 먼저 C* 를 지우면 공백으로 바꿀
    # 기회가 없어져 단어가 붙는다("간\n장" → "간장").
    text = "".join(" " if ch.isspace() else ch for ch in text)
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))
    text = " ".join(text.split())
    if not text:
        return None
    return text[:MAX_NAME_LENGTH]


@dataclass
class LocalizedFetch:
    """한 언어의 수집 결과. 어댑터가 돌려주는 형태다.

    `names` 는 **고유 상품 ID** 기준이다. 매장 응답이 그 단위이기 때문이다.
    """

    names: Dict[str, str] = field(default_factory=dict)
    #: **순회 실패.** 페이지 오류·차단·max_pages·반복 이상처럼 "무엇을 못
    #: 읽었는지 모른다" 는 것들이다. 최초 관문이 이것만 본다.
    failures: List[str] = field(default_factory=list)
    #: **데이터 품질 경고.** 끝까지 잘 읽었는데 일부 이름이 이상한 경우다.
    #: 제목 충돌이 여기 온다. 상태를 `partial` 로 만들되 순회는 완료로 본다.
    #: 섞으면 이름 하나가 충돌했다고 최초 수집 전체가 막힌다.
    warnings: List[str] = field(default_factory=list)
    pages: int = 0
    #: 왜 멈췄는지. `failures` 문자열로 정상 종료와 실패 종료를 추측하지 않는다.
    #: 플랫폼마다 정상 종료의 모습이 다르다 — Shopify 는 빈 배열, Odoo 는
    #: 새 ID 없음. 같은 "페이지 반복" 이 한쪽에서는 이상이고 한쪽에서는 정상이다.
    stop_reason: str = ""

    @property
    def traversal_complete(self) -> bool:
        """끝까지 온전히 순회했는가.

        확보율이 아무리 높아도 순회가 중간에 끊겼으면 **무엇을 놓쳤는지 모른다.**
        최초 수집에서 이 구분이 공개 여부를 가른다.
        """
        return self.stop_reason in NORMAL_STOP_REASONS and not self.failures


@dataclass
class LocaleStatus:
    """매장 meta 에 기록할 언어별 상태.

    이미지 manifest 의 어휘를 재사용하지 않는다. 이미지와 상품명은 수명주기도
    실패의 의미도 다르다. 같은 필드명을 쓰면 한쪽 기준으로 다른 쪽을 읽는다.

    **모든 수량을 상품 기준과 행 기준 두 벌로 둔다.** 하나만 두면 다음 사람이
    어느 기준인지 모른 채 나눗셈을 한다.
    """

    status: str
    canonical_products: int = 0
    canonical_rows: int = 0
    #: 매장이 실제로 준 고유 이름 수. 캐논에 없는 것도 포함한다.
    observed_products: int = 0
    #: 그중 캐논 상품에 실제로 붙은 수.
    applied_products: int = 0
    applied_rows: int = 0
    #: 이번에 못 받아 이전 값을 지킨 수.
    retained_products: int = 0
    retained_rows: int = 0
    missing_products: int = 0
    missing_rows: int = 0
    localized_only_products: int = 0
    #: 캐논에 붙은 이름 중 한글이 든 비율. 관측 지표이지 통과 조건이 아니다.
    hangul_ratio: Optional[float] = None
    last_attempt_at: Optional[str] = None
    last_success_at: Optional[str] = None
    last_error: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "status": self.status,
            "canonical_products": self.canonical_products,
            "canonical_rows": self.canonical_rows,
            "observed_products": self.observed_products,
            "applied_products": self.applied_products,
            "applied_rows": self.applied_rows,
            "retained_products": self.retained_products,
            "retained_rows": self.retained_rows,
            "missing_products": self.missing_products,
            "missing_rows": self.missing_rows,
            "localized_only_products": self.localized_only_products,
            "hangul_ratio": self.hangul_ratio,
            "last_attempt_at": self.last_attempt_at,
            "last_success_at": self.last_success_at,
            "last_error": self.last_error,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def detect_failures(
    fetch: LocalizedFetch,
    previous: Optional[LocaleStatus],
    max_pages: int,
    observed_in_canonical: int,
) -> List[str]:
    """성공처럼 보이는 실패를 찾는다.

    한국어 응답이 영어와 같다는 것은 실패가 아니다. 브랜드명처럼 매장이
    번역하지 않은 상품이 실제로 있다. 한글 포함 여부를 통과 조건으로 쓰면
    정상적인 미번역 상품 때문에 매일 실패로 뜬다.

    급감은 **고유 상품 기준끼리** 비교한다. 캐논에 없는 localized-only ID 는
    확보율에서 뺀다 — 매장이 안 파는 상품을 세면 확보율이 부풀려진다.
    """
    problems = list(fetch.failures) + list(fetch.warnings)
    if not fetch.names:
        problems.append("localized_names_empty")
    if max_pages and fetch.pages >= max_pages:
        problems.append("localized_max_pages_reached")
    if previous is not None and previous.applied_products:
        ratio = observed_in_canonical / previous.applied_products
        if ratio < SUSPICIOUS_DROP_RATIO:
            problems.append(
                f"localized_count_dropped {observed_in_canonical} < {previous.applied_products}"
            )
    return problems


def _hangul_ratio(values: Iterable[str]) -> Optional[float]:
    values = list(values)
    if not values:
        return None
    hits = sum(1 for v in values if any("가" <= ch <= "힣" for ch in v))
    return round(hits / len(values), 4)


def merge_localized(
    products: Sequence[Product],
    locale: str,
    fetch: Optional[LocalizedFetch],
    previous_urls: Dict[str, Set[str]],
    previous_names: Dict[str, Dict[str, str]],
    previous_status: Optional[LocaleStatus] = None,
    max_pages: int = 0,
    error: Optional[str] = None,
    min_initial_coverage: float = 0.0,
) -> Tuple[List[Product], LocaleStatus]:
    """현지화 이름을 상품에 붙이고 상태를 만든다.

    `products` 가 정본이다. 여기에 없는 ID 는 상품으로 추가하지 않는다.
    캐논에서 사라진 상품의 번역은 함께 사라진다 — 이전 값을 키로 들고 다니지
    않으므로 자연히 그렇게 된다.
    """
    if locale not in ALLOWED_LOCALES:
        raise ValueError(f"허용하지 않는 언어 코드: {locale!r}")

    attempted = _now()
    canonical_ids = {p.source_product_id for p in products}
    rows_by_id: Dict[str, int] = {}
    for p in products:
        rows_by_id[p.source_product_id] = rows_by_id.get(p.source_product_id, 0) + 1

    raw = {} if fetch is None else fetch.names
    incoming = {
        pid: name for pid, name in ((k, clean_name(v)) for k, v in raw.items()) if name
    }
    observed_in_canonical = len(set(incoming) & canonical_ids)

    if fetch is None:
        problems = [error or "localized_fetch_missing"]
        fatal = True
    else:
        problems = detect_failures(fetch, previous_status, max_pages, observed_in_canonical)
        fatal = not incoming or any(
            p.startswith(("localized_names_empty", "localized_count_dropped")) for p in problems
        )
        problems += _initial_gate(
            fetch, previous_status, min_initial_coverage,
            observed_in_canonical, len(canonical_ids),
        )
        fatal = fatal or any(p.startswith("localized_initial_") for p in problems)

    applied = {} if fatal else incoming
    same_product = _same_product_ids(products, previous_urls)
    merged = _apply(products, locale, applied, same_product, previous_names)

    applied_ids = {p for p in applied if p in canonical_ids}
    retained_ids = {
        p.source_product_id
        for p in merged
        if (p.localized_names or {}).get(locale) and p.source_product_id not in applied_ids
    }
    missing_ids = canonical_ids - applied_ids - retained_ids

    status = LocaleStatus(
        status=_status_of(fatal, problems, applied_ids, canonical_ids),
        canonical_products=len(canonical_ids),
        canonical_rows=len(products),
        observed_products=len(incoming),
        applied_products=len(applied_ids),
        applied_rows=sum(rows_by_id[p] for p in applied_ids),
        retained_products=len(retained_ids),
        retained_rows=sum(rows_by_id[p] for p in retained_ids),
        missing_products=len(missing_ids),
        missing_rows=sum(rows_by_id[p] for p in missing_ids),
        localized_only_products=len(set(incoming) - canonical_ids),
        hangul_ratio=_hangul_ratio([applied[p] for p in applied_ids]),
        last_attempt_at=attempted,
        last_success_at=None,  # 아래에서 채운다
        last_error="; ".join(problems) or None,
    )
    # `last_success_at` 은 **완전 수집 성공** 시각이다. partial 이나 failed 가
    # 갱신하면 "마지막으로 온전했던 때" 를 영영 알 수 없게 된다.
    previous_success = previous_status.last_success_at if previous_status else None
    status.last_success_at = attempted if status.status == COMPLETE else previous_success
    return merged, status


def _initial_gate(
    fetch: LocalizedFetch,
    previous_status: Optional[LocaleStatus],
    minimum: float,
    observed_in_canonical: int,
    canonical_products: int,
) -> List[str]:
    """최초 수집에서 일부만 받은 결과를 공개하지 않는다.

    이미 정상 수집한 이력이 있으면 급감 방어와 이전 이름 보존이 지켜주므로
    이 관문은 **한 번도 성공한 적이 없을 때만** 건다.

    **관문은 "정상적으로 끝까지 순회한 경우의 최소 ID 확보율" 이다.**
    페이지 실패·로그인 HTML·max_pages 도달처럼 순회가 불완전하면 확보율이
    99% 여도 최초 실행에서는 하나도 적용하지 않는다. 무엇을 놓쳤는지 모르는
    상태에서 "대부분 받았다" 는 근거가 되지 않는다.

    반대로 끝까지 정상적으로 돌았는데 매장이 일부 상품의 이름을 주지 않은
    것은 정상이다. 그때는 확보율만 본다.
    """
    if minimum <= 0:
        return []
    if previous_status is not None and previous_status.last_success_at:
        return []  # 최초가 아니다

    if not fetch.traversal_complete:
        return [f"localized_initial_traversal_incomplete {fetch.stop_reason or 'unknown'}"]
    if not canonical_products:
        return []
    coverage = observed_in_canonical / canonical_products
    if coverage < minimum:
        return [f"localized_initial_coverage_low {coverage:.3f} < {minimum}"]
    return []


def _status_of(
    fatal: bool, problems: Sequence[str], applied_ids: Set[str], canonical_ids: Set[str]
) -> str:
    """`complete` 은 문제가 하나도 없을 때만 준다.

    오류를 적어두고 `complete` 이라고 하면 운영자가 상태만 보고 넘어간다.
    """
    if fatal:
        return FAILED
    if problems:
        return PARTIAL
    return COMPLETE if applied_ids >= canonical_ids else PARTIAL


def _same_product_ids(
    products: Sequence[Product], previous_urls: Dict[str, Set[str]]
) -> Set[str]:
    """이전 저장본과 **같은 상품**으로 볼 ID 들.

    판정을 행이 아니라 상품 단위로 한다. variant 는 오늘 바뀔 수 있다
    (어제 v1·v2 → 오늘 v2·v3). 행마다 URL 이 정확히 있는지 보면 새로 생긴
    variant 만 이전 이름을 잃는다. 상품명은 variant 별 이름이 아니라 상품
    단위 이름이므로, 같은 상품임이 확인되면 모든 행에 적용해야 한다.

    URL 이 하나도 기록되지 않은 예전 저장본은 대조할 근거가 없으므로 같은
    상품으로 본다. 지키는 쪽이 지우는 쪽보다 싸다.
    """
    current: Dict[str, Set[str]] = {}
    for product in products:
        current.setdefault(product.source_product_id, set()).add(product.url)

    same: Set[str] = set()
    for pid, urls in current.items():
        known = previous_urls.get(pid)
        if not known or urls & known:
            same.add(pid)
    return same


def _apply(
    products: Sequence[Product],
    locale: str,
    names: Dict[str, str],
    same_product: Set[str],
    previous_names: Dict[str, Dict[str, str]],
) -> List[Product]:
    out: List[Product] = []
    for product in products:
        name = names.get(product.source_product_id)
        if name is None:
            # 이번에 못 받았다. 이전 값이 있으면 지킨다. 다만 같은 ID 가
            # 다른 상품에 재사용됐을 수 있으므로 URL 을 대조한 결과를 쓴다.
            if product.source_product_id in same_product:
                name = previous_names.get(product.source_product_id, {}).get(locale)

        localized = dict(product.localized_names or {})
        if name and name != product.name_clean:
            localized[locale] = name
        else:
            localized.pop(locale, None)

        out.append(replace(product, localized_names=localized or None))
    return out


def previous_maps(
    stored_products: Iterable[Dict[str, object]]
) -> Tuple[Dict[str, Set[str]], Dict[str, Dict[str, str]]]:
    """저장된 JSON 에서 이전 현지화 이름과 URL 집합을 뽑는다.

    같은 상품 ID 가 다른 상품에 재사용되는 경우를 대비해 URL 도 함께 본다.
    variant 행마다 URL 이 다르므로 집합으로 모은다.
    """
    urls: Dict[str, Set[str]] = {}
    names: Dict[str, Dict[str, str]] = {}
    for row in stored_products:
        pid = str(row.get("source_product_id"))
        url = row.get("url")
        if isinstance(url, str) and url:
            urls.setdefault(pid, set()).add(url)
        stored = row.get("localized_names")
        if isinstance(stored, dict) and stored:
            cleaned = {
                str(k): clean_name(v)
                for k, v in stored.items()
                if str(k) in ALLOWED_LOCALES
            }
            cleaned = {k: v for k, v in cleaned.items() if v}
            if cleaned:
                names.setdefault(pid, {}).update(cleaned)
    return urls, names


#: 현지화 병합이 절대 건드리면 안 되는 필드. 하나라도 바뀌면 실패다.
CANONICAL_FIELDS = (
    "source_product_id", "source_variant_id", "variant_name", "name_raw", "name_clean",
    "price", "compare_at_price", "availability", "url", "source_image_url",
    "source_categories", "source_product_type", "source_tags", "source_collections",
    "category_ids", "expiry_date", "promotion_label", "gtin_candidate", "price_status",
)


class CanonicalChanged(Exception):
    """현지화 병합이 정본을 건드렸다. 숨기지 않고 수집을 실패시킨다."""


def assert_canonical_unchanged(before: Sequence[Product], after: Sequence[Product]) -> None:
    """병합 전후를 전수 대조한다.

    **같은 한 번의 수집 결과끼리 비교해야 한다.** 저장된 어제 데이터와 오늘
    네트워크 응답을 비교하면 실제 가격·재고 변동이 섞여 판정이 무의미해진다.
    """
    if len(before) != len(after):
        raise CanonicalChanged(f"행 수가 바뀌었다 {len(before)} → {len(after)}")
    for index, (old, new) in enumerate(zip(before, after)):
        for name in CANONICAL_FIELDS:
            if getattr(old, name) != getattr(new, name):
                raise CanonicalChanged(
                    f"{index}행 {old.source_product_id} 의 {name} 이 바뀌었다"
                )


def status_from_dict(raw: object) -> Optional[LocaleStatus]:
    """저장된 상태를 복원한다.

    `LocaleStatus(**raw)` 로 믿지 않는다. 옛 schema 나 손으로 넣은 필드가
    있으면 그대로 터진다. 아는 필드만, 타입이 맞을 때만 받는다.
    """
    if not isinstance(raw, dict):
        return None
    status = raw.get("status")
    if status not in (COMPLETE, PARTIAL, FAILED):
        return None
    restored = LocaleStatus(status=status)
    for name, value in raw.items():
        if not hasattr(restored, name) or name == "status":
            continue
        current = getattr(restored, name)
        if isinstance(current, int) and isinstance(value, int) and not isinstance(value, bool):
            setattr(restored, name, value)
        elif current is None and isinstance(value, (str, float, int)) and not isinstance(value, bool):
            setattr(restored, name, value)
    return restored
