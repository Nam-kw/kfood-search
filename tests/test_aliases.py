"""별칭의 카테고리 ID 계약.

카테고리 체계가 둘이다. 베타를 끄는 것이 공식 복구 경로라서 둘 다 살아 있어야
한다.

    beta ON   config/category_rules.json   새 15종 + 논할랄
    beta OFF  config/categories.json       기존 12종

별칭의 `categories` 는 상품의 `c` 와 대조된다. 한쪽 체계의 ID 만 적으면 다른
모드에서 그 그룹의 가산점이 통째로 죽는다. **실제로 그렇게 죽어 있었다.**
상품이 새 15종으로 넘어갔는데 별칭이 옛 ID 를 가리켜, 21개 그룹 중 11개가
새 체계에서 무효였다(2026-09-02 확인).

여기서 보는 것은 함수가 아니라 **설정 파일**이다. 채점 계약은
`e2e/search-scoring.spec.ts` 가 실제 함수를 불러 확인한다. 그쪽은 fixture 에
카테고리를 직접 쓰기 때문에 이 오류를 잡지 못한다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(name: str):
    return json.loads((ROOT / "config" / name).read_text(encoding="utf-8"))


ALIASES = _read("aliases.json")
NEW_IDS = {entry["id"] for entry in _read("category_rules.json")["categories"]}
OLD_IDS = {entry["id"] for entry in _read("categories.json")}

WITH_CATEGORIES = [group for group in ALIASES if group.get("categories")]


def _label(group) -> str:
    return group["syn"][0]


def test_both_category_systems_are_still_defined() -> None:
    """한쪽을 지우면 이 파일의 다른 검사가 모두 무의미해진다."""
    assert len(NEW_IDS) == 15, NEW_IDS
    assert len(OLD_IDS) == 12, OLD_IDS


def test_there_is_something_to_check() -> None:
    assert len(WITH_CATEGORIES) >= 20, "별칭이 통째로 비면 아래 검사가 조용히 통과한다"


@pytest.mark.parametrize("group", WITH_CATEGORIES, ids=_label)
def test_every_alias_category_exists_in_one_of_the_two_systems(group) -> None:
    """오타나 사라진 ID 를 잡는다. 두 체계의 합집합 밖이면 영원히 안 걸린다."""
    unknown = [c for c in group["categories"] if c not in NEW_IDS | OLD_IDS]
    assert not unknown, f"{_label(group)} 의 {unknown} 는 어느 체계에도 없다"


@pytest.mark.parametrize("group", WITH_CATEGORIES, ids=_label)
def test_every_alias_works_in_both_modes(group) -> None:
    """그룹마다 두 체계 각각에서 최소 하나는 유효해야 한다.

    ID 를 1:1 로 짝짓지 않는다. `즉석밥` 은 구 `rice-grains` · 신 `ready-meals`
    처럼 이름이 다른 채로 양쪽을 만족한다. 반대로 `noodles` 처럼 두 체계에
    같은 이름으로 있는 ID 는 그 하나로 양쪽을 만족한다.
    """
    categories = group["categories"]
    assert any(c in NEW_IDS for c in categories), f"{_label(group)} 는 베타 ON 에서 죽는다"
    assert any(c in OLD_IDS for c in categories), f"{_label(group)} 는 베타 OFF(복구) 에서 죽는다"


def test_published_index_carries_the_same_aliases() -> None:
    """인덱서가 별칭을 공개 인덱스에 그대로 싣는다. 갱신을 잊으면 라이브가 옛 값이다."""
    published = json.loads(
        (ROOT / "public/data/search-index.json").read_text(encoding="utf-8"))["aliases"]
    assert published == ALIASES
