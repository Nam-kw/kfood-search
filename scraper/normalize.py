from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Iterable, List, Optional, Tuple


SPACE_RE = re.compile(r"\s+")
PRICE_RE = re.compile(r"(?:AED|DHS)?\s*([0-9]+(?:[.,][0-9]{1,2})?)\s*(?:AED|DHS)?", re.I)
GTIN_RE = re.compile(r"(?<!\d)(\d{12,14})(?!\d)")
EXPIRY_RE = re.compile(
    r"(?:유통기한|exp(?:iry|\.?\s*date)?|best\s*before)\s*[:;_\- ]*"
    r"(20\d{2})[.\-/ ]+(1[0-2]|0?[1-9])[.\-/ ]+(3[01]|[12]\d|0?[1-9])",
    re.I,
)
PROMOTION_PATTERNS = (
    (re.compile(r"weekend\s*sale", re.I), "Weekend Sale"),
    (re.compile(r"special\s*sale", re.I), "Special Sale"),
    (re.compile(r"(?<!\d)1\s*\+\s*1(?!\d)", re.I), "1+1"),
    (re.compile(r"\bfree\b", re.I), "Free"),
    (re.compile(r"\bgift\b", re.I), "Gift"),
)


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).lower()
    chars = []
    for char in value:
        category = unicodedata.category(char)
        chars.append(" " if category.startswith(("P", "S")) else char)
    return SPACE_RE.sub(" ", "".join(chars)).strip()


def parse_price(value: str) -> Optional[float]:
    if not value:
        return None
    match = PRICE_RE.search(unicodedata.normalize("NFKC", value).replace(",", ""))
    if not match:
        return None
    try:
        amount = Decimal(match.group(1).replace(",", "."))
    except InvalidOperation:
        return None
    return float(amount) if amount > 0 else None


def is_valid_gtin(value: str) -> bool:
    if not value.isdigit() or len(value) not in {8, 12, 13, 14}:
        return False
    digits = [int(char) for char in value]
    check = digits.pop()
    total = 0
    for offset, digit in enumerate(reversed(digits), start=1):
        total += digit * (3 if offset % 2 == 1 else 1)
    return (10 - total % 10) % 10 == check


def normalize_gtin(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if len(digits) == 12:
        digits = f"0{digits}"
    return digits if is_valid_gtin(digits) else None


def extract_gtin(value: str) -> Optional[str]:
    for match in GTIN_RE.finditer(value):
        candidate = normalize_gtin(match.group(1))
        if candidate:
            return candidate
    return None


def extract_metadata(name_raw: str) -> Tuple[str, Optional[str], Optional[str], Optional[str]]:
    expiry_date = None
    expiry_match = EXPIRY_RE.search(name_raw)
    if expiry_match:
        try:
            expiry_date = datetime(
                int(expiry_match.group(1)),
                int(expiry_match.group(2)),
                int(expiry_match.group(3)),
            ).date().isoformat()
        except ValueError:
            expiry_date = None

    labels: List[str] = []
    for pattern, label in PROMOTION_PATTERNS:
        if pattern.search(name_raw):
            labels.append(label)
    promotion = " · ".join(dict.fromkeys(labels)) or None
    gtin = extract_gtin(name_raw)

    clean = name_raw
    clean = re.sub(r"\[\s*\d{12,14}\s*\]", " ", clean)
    clean = EXPIRY_RE.sub(" ", clean)
    clean = re.sub(r"(?:포장일)\s*[:;_\- ]*20\d{2}[.\-/ ]+\d{1,2}[.\-/ ]+\d{1,2}", " ", clean)
    for pattern, _ in PROMOTION_PATTERNS:
        clean = pattern.sub(" ", clean)
    clean = clean.replace("~~", " ").replace("_", " ")
    clean = SPACE_RE.sub(" ", clean).strip(" ]-_:;")
    if not clean:
        clean = name_raw.strip()
    return clean, expiry_date, promotion, gtin


def classify_categories(
    name: str,
    source_categories: Iterable[str],
    definitions: list,
    shop: Optional[str] = None,
) -> List[str]:
    source_categories = list(source_categories)
    matches: List[str] = []
    consumed_sources = set()
    if shop:
        for definition in definitions:
            exact_sources = definition.get("sources", {}).get(shop, [])
            for source in source_categories:
                if source in exact_sources:
                    matches.append(definition["id"])
                    consumed_sources.add(source)

    # An explicit household source category is authoritative. Product names for
    # bowls or containers often mention the food they are meant to hold (e.g.
    # "soy-sauce dish"), which must not reclassify the utensil as food.
    if "household" in matches:
        return list(dict.fromkeys(matches))

    generic_sources = [source for source in source_categories if source not in consumed_sources]
    haystack = normalize_text(" ".join([name, *generic_sources]))
    tokens = set(haystack.split())
    for definition in definitions:
        for raw_term in definition["terms"]:
            term = normalize_text(raw_term)
            if (" " in term and term in haystack) or (" " not in term and term in tokens):
                if definition["id"] not in matches:
                    matches.append(definition["id"])
                break
    return matches or ["other"]


def has_explicit_free_promotion(text: str) -> bool:
    normalized = normalize_text(text)
    return any(term in normalized.split() for term in ("free", "gift"))
