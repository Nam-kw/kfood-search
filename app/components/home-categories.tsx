"use client";

import {
  Beef,
  ChevronDown,
  Cookie,
  CupSoda,
  Fish,
  House,
  Leaf,
  Milk,
  NotebookPen,
  Package,
  Salad,
  ShieldAlert,
  Snowflake,
  Soup,
  Sparkles,
  Waves,
  CookingPot,
} from "lucide-react";
import { useEffect, useState } from "react";

export type HomeCategory = { id: string; ko: string; en: string };

const categoryIcons: Record<string, typeof Soup> = {
  noodles: Soup,
  "rice-grains-flour": Waves,
  "sauces-seasonings": CookingPot,
  "kimchi-sides": Leaf,
  "ready-meals": Package,
  "snacks-bakery-desserts": Cookie,
  beverages: CupSoda,
  produce: Salad,
  "tofu-dairy-eggs": Milk,
  meat: Beef,
  "seafood-fishcake-dried": Fish,
  seaweed: Snowflake,
  "household-kitchen": House,
  "beauty-personal-care": Sparkles,
  "lifestyle-stationery": NotebookPen,
  "non-halal": ShieldAlert,
};

function CategoryLinks({ categories, className }: { categories: HomeCategory[]; className: string }) {
  return (
    <div className={`category-grid ${className}`}>
      {categories.map((category) => {
        const Icon = categoryIcons[category.id] || Package;
        return (
          <a href={`/category?c=${category.id}`} key={category.id}>
            <Icon size={21} aria-hidden="true" />
            <span>{category.ko}</span>
          </a>
        );
      })}
    </div>
  );
}

export function HomeCategories({ categories }: { categories: HomeCategory[] }) {
  const featured = categories.slice(0, 8);
  const additional = categories.slice(8);
  const [expanded, setExpanded] = useState(false);
  const [ready, setReady] = useState(false);

  // 서버 HTML의 버튼은 핸들러가 붙기 전까지 잠가 클릭 유실을 막는다.
  useEffect(() => setReady(true), []);

  return (
    <>
      <CategoryLinks categories={featured} className="featured-categories" />
      {additional.length > 0 && (
        <>
          <div id="additional-home-categories" hidden={!expanded}>
            <CategoryLinks categories={additional} className="additional-categories" />
          </div>
          <button
            className={`category-more-toggle${expanded ? " is-expanded" : ""}`}
            type="button"
            aria-expanded={expanded}
            aria-controls="additional-home-categories"
            disabled={!ready}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "카테고리 접기" : "더 많은 카테고리 보기"}
            <ChevronDown size={17} aria-hidden="true" />
          </button>
        </>
      )}
    </>
  );
}
