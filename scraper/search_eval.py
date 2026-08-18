from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from scraper.search import search_items


def read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    index = read_json(root / "public/data/search-index.json")
    queries = read_json(root / "config/representative_queries.json")
    report = []
    for row in queries:
        query = row["query"]
        results = search_items(query, index["items"], index.get("aliases", []))
        by_shop = defaultdict(list)
        for item in results:
            if len(by_shop[item["s"]]) < 5:
                by_shop[item["s"]].append(
                    {
                        "rid": item["rid"],
                        "name": item["n"],
                        "availability": item.get("a"),
                        "price": item.get("p"),
                    }
                )
        report.append(
            {
                "query": query,
                "shops_with_results": len(by_shop),
                "top_by_shop": dict(sorted(by_shop.items())),
                "manual_relevance_review": None,
            }
        )
    destination = root / "data/search-evaluation.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    enough_stores = sum(row["shops_with_results"] >= 2 for row in report)
    print(f"{enough_stores}/{len(report)} queries return results from at least two shops")
    print(f"manual relevance review: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

