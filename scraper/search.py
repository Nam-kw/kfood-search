from __future__ import annotations

from typing import Any, Dict, Iterable, List, Tuple
import re

from scraper.normalize import normalize_text


CONTEXT_TOKENS = {"한국", "korean", "kfood", "k food"}
HANGUL_RE = re.compile(r"^[가-힣]+$")


def expand_query(query: str, alias_groups: Iterable[Dict[str, Any]]) -> List[Tuple[str, float]]:
    normalized = normalize_text(query)
    expanded: Dict[str, float] = {normalized: 1.0}
    for group in alias_groups:
        strong = [normalize_text(value) for value in group.get("syn", [])]
        weak = [normalize_text(value) for value in group.get("weak", [])]
        if normalized in strong:
            for value in strong:
                expanded[value] = max(expanded.get(value, 0), 0.8 if value != normalized else 1.0)
            for value in weak:
                expanded[value] = max(expanded.get(value, 0), 0.3)
        elif normalized in weak:
            for value in strong:
                expanded[value] = max(expanded.get(value, 0), 0.3)
    return sorted(expanded.items(), key=lambda item: (-item[1], item[0]))


def search_items(
    query: str,
    items: Iterable[Dict[str, Any]],
    alias_groups: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    normalized = normalize_text(query)
    if not normalized:
        return []
    query_tokens = normalized.split()
    term_groups = _query_term_groups(query, alias_groups)
    preferred_categories = _preferred_categories(query, alias_groups)
    ranked = []
    for item in items:
        name = normalize_text(" ".join(filter(None, [item.get("n"), item.get("vn")])))
        name_tokens = set(name.split())
        score = 0.0
        if name == normalized:
            score = 100.0
        elif all(_term_matches(token, name, name_tokens) for token in query_tokens):
            score = 80.0
        else:
            matched_weights = []
            for group in term_groups:
                weights = [
                    weight
                    for expansion, weight in group
                    if _term_matches(expansion, name, name_tokens)
                ]
                if not weights:
                    matched_weights = []
                    break
                matched_weights.append(max(weights))
            if matched_weights:
                score = 50.0 * (sum(matched_weights) / len(matched_weights))
        if score <= 0:
            continue
        if preferred_categories.intersection(item.get("c", [])):
            score += 20
        if item.get("a") == "out_of_stock":
            score -= 1000
        ranked.append((score, item))
    ranked.sort(
        key=lambda pair: (
            -pair[0],
            pair[1].get("p") is None,
            pair[1].get("p") or 0,
            pair[1]["rid"],
        )
    )
    return [item for _, item in ranked]


def _query_term_groups(
    query: str,
    alias_groups: Iterable[Dict[str, Any]],
) -> List[List[Tuple[str, float]]]:
    alias_groups = list(alias_groups)
    normalized = normalize_text(query)
    whole = expand_query(normalized, alias_groups)
    if len(whole) > 1:
        return [whole]
    tokens = normalized.split()
    if len(tokens) > 1:
        tokens = [token for token in tokens if token not in CONTEXT_TOKENS]
    return [expand_query(token, alias_groups) for token in tokens]


def _preferred_categories(query: str, alias_groups: Iterable[Dict[str, Any]]) -> set:
    normalized = normalize_text(query)
    tokens = set(normalized.split())
    categories = set()
    for group in alias_groups:
        terms = {
            normalize_text(term)
            for term in [*group.get("syn", []), *group.get("weak", [])]
        }
        if normalized in terms or tokens.intersection(terms):
            categories.update(group.get("categories", []))
    return categories


def _term_matches(term: str, normalized_name: str, name_tokens: set) -> bool:
    term = normalize_text(term)
    if HANGUL_RE.fullmatch(term) and len(term) >= 2:
        return term in normalized_name
    return all(token in name_tokens for token in term.split())
