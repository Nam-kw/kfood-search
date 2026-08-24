"""1D dry-run 분류기. 저장된 원본 신호만 읽는다. 네트워크·쓰기 없음.

라이브 분류(`scraper.normalize.classify_categories`)를 대체하지 않는다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .normalize import normalize_text

# Shopify 어댑터가 source_categories 를 product_type + tags 로 만든다. 같은
# 신호를 두 번 세면 합의가 아닌데도 근거가 부풀어 오른다.
SHOPIFY_SHOPS = frozenset({"asaks", "1004"})
DERIVED_FIELD = "source_categories"
SIGNAL_FIELDS = ("source_product_type", "source_categories", "source_tags", "source_collections")

# 매장 표기가 없더라도 이름 자체가 돼지고기를 명시하면 공개 필터에 반영한다.
# 단일 글자 `돈`이나 `삼겹`은 쓰지 않는다. `우삼겹` 같은 소고기를 함께 잡기
# 때문이다. bacon·ham·sausage·gelatin도 할랄 대체품이 있어 검토 신호로만 둔다.
NON_HALAL_NAME_STRONG_RE = re.compile(
    r"(?:\bpork\b|\bporcine\b|\blard\b|돼지고기|돼지|돈육|돈까스|돈가스|돈카츠|(?<![우소])삼겹살|오겹살)",
    re.I,
)
NON_HALAL_NAME_REVIEW_RE = re.compile(
    r"(?:\bbacon\b|\bham\b|\bsausage\b|\bgelatin\b|베이컨|햄|소시지|젤라틴|목살)",
    re.I,
)
# 돼지고기 이름이 실제 성분이 아니라 용도 설명에만 등장하는 흔한 경우다.
NON_HALAL_USE_CONTEXT_RE = re.compile(r"(?:어울|궁합|곁들)", re.I)
NON_HALAL_NAME_EXCEPTION_RE = re.compile(r"(?:돼지바)", re.I)
CJK_RE = re.compile(r"[㄰-㆏가-힯一-鿿]")


@dataclass(frozen=True)
class Evidence:
    field: str
    value: str
    specificity: str            # specific | broad | attribute | name
    maps_to: Tuple[str, ...]
    core: str = ""              # 속성을 뗀 라벨. 상하위 관계는 이것으로 본다


@dataclass(frozen=True)
class Ignored:
    value: str
    reason: str


@dataclass
class Result:
    shop: str
    source_product_id: str
    url: str
    name_clean: str
    primary_category: Optional[str] = None
    candidates: List[str] = field(default_factory=list)
    confidence: str = "review"
    category_review_reason: Optional[str] = None
    conflict_class: Optional[str] = None
    resolution_reason: Optional[str] = None
    storage: str = "unknown"
    storage_review_reason: Optional[str] = None
    halal_status: str = "unknown"
    halal_review_reason: Optional[str] = None
    marketing_flags: List[str] = field(default_factory=list)
    channel_flags: List[str] = field(default_factory=list)
    evidence: List[Evidence] = field(default_factory=list)
    ignored: List[Ignored] = field(default_factory=list)
    unmapped_labels: List[str] = field(default_factory=list)

    @property
    def key(self) -> Tuple[str, str]:
        # 매장이 다르면 같은 상품 ID 가 겹친다 (dkj/shinsunmi 206건).
        return (self.shop, self.source_product_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "shop": self.shop,
            "source_product_id": self.source_product_id,
            "url": self.url,
            "name_clean": self.name_clean,
            "primary_category": self.primary_category,
            "candidates": self.candidates,
            "confidence": self.confidence,
            "category_review_reason": self.category_review_reason,
            "conflict_class": self.conflict_class,
            "resolution_reason": self.resolution_reason,
            "storage": self.storage,
            "storage_review_reason": self.storage_review_reason,
            "halal_status": self.halal_status,
            "halal_review_reason": self.halal_review_reason,
            "marketing_flags": self.marketing_flags,
            "channel_flags": self.channel_flags,
            "evidence": [
                {"field": e.field, "value": e.value,
                 "specificity": e.specificity, "maps_to": list(e.maps_to)}
                for e in self.evidence
            ],
            "ignored": [{"value": i.value, "reason": i.reason} for i in self.ignored],
            "unmapped_labels": self.unmapped_labels,
        }


class Rules:
    def __init__(self, payload: Dict[str, Any]) -> None:
        self.categories = [c["id"] for c in payload["categories"]]
        self.category_meta = {c["id"]: c for c in payload["categories"]}
        self.labels: Dict[str, Dict[str, Any]] = payload["labels"]
        self.affixes: Dict[str, List[str]] = payload["affixes"]
        self.flag_kind: Dict[str, str] = payload["flag_kind"]
        self.name_terms = self._compile_terms(payload["name_terms"])
        classes = payload.get("conflict_classes", {})
        self.parent_child = {
            (pair["parent"], pair["child"]) for pair in classes.get("parent_child", [])
        }
        self.noisy_labels = set(classes.get("noisy_labels", []))
        self.broad_store_labels = set(payload.get("broad_store_labels", {}))
        self.taxonomy_overlap_pairs = [list(p) for p in classes.get("taxonomy_overlap", [])]
        self.priority_terms: Dict[str, List[str]] = payload.get("priority_terms", {})
        # '통조림' 안의 '조림' 처럼, 더 긴 낱말에 삼켜지는 오탐을 막는다.
        self.term_exceptions: Dict[str, List[str]] = payload.get("name_term_exceptions", {})
        self.taxonomy_overlap = {frozenset(pair) for pair in classes.get("taxonomy_overlap", [])}
        unknown = {
            cid
            for entry in self.labels.values()
            for cid in entry.get("c", [])
            if cid not in self.category_meta
        } | {cid for cid in self.name_terms if cid not in self.category_meta}
        if unknown:
            raise ValueError(f"규칙이 없는 카테고리를 가리킨다: {sorted(unknown)}")

    @staticmethod
    def _compile_terms(raw: Dict[str, List[str]]) -> Dict[str, List[str]]:
        # 한 글자 CJK 단어는 substring 매칭에서 오탐이 심하다("김"→"김치","김밥").
        compiled: Dict[str, List[str]] = {}
        for cid, terms in raw.items():
            kept = [t for t in terms if not (CJK_RE.search(t) and len(t.strip()) < 2)]
            compiled[cid] = kept
        return compiled

    @classmethod
    def load(cls, path: Path) -> "Rules":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def split_attributes(self, label: str) -> Tuple[str, Optional[str], Optional[str]]:
        """복합 라벨에서 보관·할랄 속성을 떼어내고 카테고리 근거만 남긴다."""
        core, storage, halal = label.strip(), None, None
        changed = True
        while changed:
            changed = False
            for suffix in self.affixes["halal_suffix"]:
                if core.lower().endswith(suffix.lower()) and len(core) > len(suffix):
                    core, halal, changed = core[: -len(suffix)].strip(), "non_halal", True
            for suffix in self.affixes["frozen_suffix"]:
                if core.lower().endswith(suffix.lower()) and len(core) > len(suffix):
                    core, storage, changed = core[: -len(suffix)].strip(), "frozen", True
            for prefix in self.affixes["frozen_prefix"]:
                if core.lower().startswith(prefix.lower()) and len(core) > len(prefix):
                    core, storage, changed = core[len(prefix):].strip(), "frozen", True
            for prefix in self.affixes["chilled_prefix"]:
                if core.lower().startswith(prefix.lower()) and len(core) > len(prefix):
                    core, storage, changed = core[len(prefix):].strip(), "chilled", True
        return core, storage, halal

    def outranked_parents(self, labels: Set[str]) -> Set[str]:
        """하위 라벨이 함께 있으면 상위 라벨은 카테고리 판정에서 진다."""
        return {
            parent for parent, child in self.parent_child
            if parent in labels and child in labels
        }

    def classify_conflict(self, labels: Set[str], categories: Set[str]) -> str:
        """충돌을 유형별로 분해만 한다. 여기서 해소하지 않는다."""
        if any((a, b) in self.parent_child for a in labels for b in labels):
            return "parent_child"
        if labels & self.noisy_labels:
            return "noisy_collection"
        if any(pair <= categories for pair in self.taxonomy_overlap):
            return "taxonomy_overlap"
        return "genuine_conflict"

    @staticmethod
    def strip_accessories(name: str) -> str:
        """'국밥 1.6kg/부추무침,양념장,새우젓 포함' 의 구성품 나열을 떼어낸다.

        쉼표가 있는 꼬리만 자른다. '소불고기/볶음 700g' 처럼 상품명 자체에
        슬래시가 들어간 경우를 지우면 안 된다.
        """
        head, sep, tail = name.partition("/")
        return head.strip() if sep and "," in tail else name

    def priority_hit(self, name: str) -> Optional[str]:
        """상품 본체를 정하는 단어. 재료·용도 표시를 이긴다."""
        haystack = normalize_text(name)
        for cid, terms in self.priority_terms.items():
            if any(normalize_text(term) in haystack for term in terms):
                return cid
        return None

    def name_matches(self, name: str) -> List[str]:
        name = self.strip_accessories(name)
        priority = self.priority_hit(name)
        if priority:
            return [priority]
        haystack = normalize_text(name)
        tokens = set(haystack.split())
        hits: List[str] = []
        for cid, terms in self.name_terms.items():
            for raw in terms:
                term = normalize_text(raw)
                if not term:
                    continue
                field = haystack
                for blocker in self.term_exceptions.get(raw, ()):
                    field = field.replace(normalize_text(blocker), " ")
                matched = (term in field if (CJK_RE.search(term) or " " in term)
                           else term in set(field.split()))
                if matched:
                    hits.append(cid)
                    break
        return hits


def signal_fields(shop: str) -> Tuple[str, ...]:
    """shopify 매장에서는 파생 필드를 독립 근거로 세지 않는다."""
    if shop in SHOPIFY_SHOPS:
        return tuple(f for f in SIGNAL_FIELDS if f != DERIVED_FIELD)
    return SIGNAL_FIELDS


def _labels_of(product: Dict[str, Any], fields: Sequence[str]) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for name in fields:
        value = product.get(name)
        values = [value] if isinstance(value, str) else (value or [])
        for item in values:
            if isinstance(item, str) and item.strip():
                out.append((name, item.strip()))
    return out


def classify(product: Dict[str, Any], shop: str, rules: Rules) -> Result:
    result = Result(
        shop=shop,
        source_product_id=str(product.get("source_product_id") or ""),
        url=product.get("url") or "",
        name_clean=product.get("name_clean") or product.get("name_raw") or "",
    )

    specific: Set[str] = set()
    broad_sets: List[Set[str]] = []
    storages: Set[str] = set()
    flags: List[str] = []
    seen_labels: Set[str] = set()
    had_label = False

    for field_name, label in _labels_of(product, signal_fields(shop)):
        had_label = True
        if label in seen_labels:
            continue
        seen_labels.add(label)

        core, affix_storage, affix_halal = rules.split_attributes(label)
        if affix_storage:
            storages.add(affix_storage)
        if affix_halal:
            result.halal_status = "non_halal"

        entry = rules.labels.get(core) or rules.labels.get(label)
        if entry is None:
            if core and not affix_storage and not affix_halal:
                result.unmapped_labels.append(label)
            continue

        if entry.get("storage"):
            storages.add(entry["storage"])
        if entry.get("halal"):
            result.halal_status = entry["halal"]
        flag = entry.get("flag")
        if flag:
            flags.append(flag)
            result.ignored.append(Ignored(value=label, reason=flag))

        cats = tuple(entry.get("c", []))
        if not cats:
            if not flag:
                result.ignored.append(
                    Ignored(value=label, reason="storage" if entry.get("storage") else "halal")
                )
            continue
        kind = "specific" if len(cats) == 1 else "broad"
        result.evidence.append(Evidence(field_name, label, kind, cats, core or label))
        if kind == "specific":
            specific.add(cats[0])
        else:
            broad_sets.append(set(cats))

    if shop in SHOPIFY_SHOPS and product.get(DERIVED_FIELD):
        result.ignored.append(Ignored(value=DERIVED_FIELD, reason="shopify_derived"))

    for flag in dict.fromkeys(flags):
        target = result.channel_flags if rules.flag_kind.get(flag) == "channel" else result.marketing_flags
        target.append(flag)

    _decide_category(result, rules, specific, broad_sets, had_label)
    _decide_storage(result, storages)
    _decide_halal(result)
    return result


def _decide_category(
    result: Result, rules: Rules, specific: Set[str], broad_sets: List[Set[str]], had_label: bool
) -> None:
    if len(specific) == 1:
        result.primary_category = next(iter(specific))
        result.candidates = [result.primary_category]
        # high 는 '충돌이 없었다' 가 아니라 '충분히 구체적인 근거가 있다' 여야 한다.
        # 매장이 넓게 쓰는 라벨 하나만으로는 확정하지 않는다.
        sources = {e.core for e in result.evidence if e.specificity == "specific"}
        only_broad = bool(sources) and sources <= rules.broad_store_labels
        result.confidence = "medium" if only_broad else "high"
        if only_broad:
            result.resolution_reason = "broad_store_label_only"
        return
    if len(specific) > 1:
        specific_evidence = [e for e in result.evidence if e.specificity == "specific"]
        cores = {e.core for e in specific_evidence}
        losers = rules.outranked_parents(cores)
        # 잡음 컬렉션(예: Kitchen Essentials)은 카테고리 근거에서 진다.
        # 잡음만 남으면 survivors 가 비어 아래 분기가 실패하고 review 로 간다.
        noisy = cores & rules.noisy_labels
        losers = losers | noisy
        survivors = {
            cat for e in specific_evidence if e.core not in losers for cat in e.maps_to
        }
        if losers and len(survivors) == 1:
            # 상위 근거를 지우지 않는다. evidence 에 남기고 무시된 이유만 붙인다.
            result.primary_category = next(iter(survivors))
            result.candidates = [result.primary_category]
            result.confidence = "medium"
            result.conflict_class = "parent_child" if losers - noisy else "noisy_collection"
            result.resolution_reason = (
                "parent_child_precedence" if losers - noisy else "noisy_collection_ignored"
            )
            for evidence in specific_evidence:
                if evidence.core in losers:
                    result.ignored.append(Ignored(
                        value=evidence.value,
                        reason="noisy_collection" if evidence.core in noisy else "outranked_by_child"))
            return
        result.candidates = sorted(specific)
        result.confidence = "review"
        result.category_review_reason = "conflicting_specific"
        # 상하위를 걷어내도 안 풀리면 남은 라벨로 유형을 다시 본다.
        remaining = {e.core for e in specific_evidence if e.core not in losers} or cores
        result.conflict_class = rules.classify_conflict(remaining, survivors or specific)
        return

    name_hits = rules.name_matches(result.name_clean)
    if broad_sets:
        union: Set[str] = set().union(*broad_sets)
        intersection: Set[str] = set(broad_sets[0]).intersection(*broad_sets[1:])
        pool = intersection if len(intersection) == 1 else union
        narrowed = pool & set(name_hits)
        chosen = narrowed if len(narrowed) == 1 else (pool if len(pool) == 1 else set())
        if len(chosen) == 1:
            result.primary_category = next(iter(chosen))
            result.candidates = [result.primary_category]
            result.confidence = "medium"
            if narrowed:
                result.evidence.append(
                    Evidence("name_clean", result.name_clean, "name", tuple(sorted(narrowed)), result.name_clean)
                )
            return
        result.candidates = sorted(pool)
        result.confidence = "review"
        result.category_review_reason = "unresolved_broad"
        return

    unique_hits = list(dict.fromkeys(name_hits))
    if len(unique_hits) == 1:
        result.primary_category = unique_hits[0]
        result.candidates = unique_hits
        result.confidence = "low"
        result.evidence.append(
            Evidence("name_clean", result.name_clean, "name", (unique_hits[0],), result.name_clean)
        )
        return
    if len(unique_hits) > 1:
        result.candidates = sorted(unique_hits)
        result.confidence = "review"
        result.category_review_reason = "unresolved_name"
        return

    result.candidates = []
    result.confidence = "review"
    result.category_review_reason = "no_matching_rule" if had_label else "no_signal"


def _decide_storage(result: Result, storages: Set[str]) -> None:
    real = {s for s in storages if s != "ambiguous"}
    if "ambiguous" in storages and not real:
        result.storage_review_reason = "ambiguous_label"
        return
    if len(real) == 1:
        result.storage = next(iter(real))
    elif len(real) > 1:
        result.storage_review_reason = "conflicting_storage:" + ",".join(sorted(real))


def _decide_halal(result: Result) -> None:
    if result.halal_status != "unknown":
        return
    strong = NON_HALAL_NAME_STRONG_RE.search(result.name_clean)
    # '돈까스 소스', '돼지갈비 양념'은 고기 자체가 아닐 수 있다. 소스 카테고리와
    # '삼겹살과 잘 어울림' 같은 용도 문구는 자동 제외하지 않고 검토 대상으로 둔다.
    use_only = result.primary_category == "sauces-seasonings" or bool(
        NON_HALAL_USE_CONTEXT_RE.search(result.name_clean)
    ) or bool(NON_HALAL_NAME_EXCEPTION_RE.search(result.name_clean))
    if strong and not use_only:
        result.halal_status = "non_halal"
        result.halal_review_reason = "name_explicit_non_halal"
    elif strong or NON_HALAL_NAME_REVIEW_RE.search(result.name_clean):
        # 카테고리 판정은 건드리지 않는다. 애매한 이름은 검토 사유로만 남긴다.
        result.halal_review_reason = "name_suggests_non_halal"


def classify_shop(products: Iterable[Dict[str, Any]], shop: str, rules: Rules) -> List[Result]:
    return [classify(product, shop, rules) for product in products]
