"use client";

import { Check, Store } from "lucide-react";
import { useMemo, useState } from "react";
import { ProductCard } from "./product-card";
import type { Product, Shops } from "@/app/lib/catalog";

type CatalogBrowserProps = {
  products: Product[];
  shops: Shops;
  defaultSort?: "relevance" | "low" | "high";
};

export function CatalogBrowser({ products, shops, defaultSort = "relevance" }: CatalogBrowserProps) {
  const [shop, setShop] = useState("all");
  const [inStockOnly, setInStockOnly] = useState(true);
  const [sort, setSort] = useState(defaultSort);
  const [limit, setLimit] = useState(36);

  const filtered = useMemo(() => {
    const next = products.filter((product) => (shop === "all" || product.s === shop) && (!inStockOnly || product.a !== "out_of_stock"));
    if (sort === "low") next.sort((a, b) => a.p - b.p || a.rid.localeCompare(b.rid));
    if (sort === "high") next.sort((a, b) => b.p - a.p || a.rid.localeCompare(b.rid));
    return next;
  }, [products, shop, inStockOnly, sort]);

  return (
    <>
      <div className="catalog-toolbar">
        <label className="filter-field"><Store size={17} aria-hidden="true" /><span className="sr-only">매장</span><select value={shop} onChange={(event) => { setShop(event.target.value); setLimit(36); }}><option value="all">모든 매장</option>{Object.entries(shops).map(([id, value]) => <option value={id} key={id}>{value.name}</option>)}</select></label>
        <button className={inStockOnly ? "filter-active" : ""} type="button" aria-pressed={inStockOnly} onClick={() => setInStockOnly((value) => !value)}><Check size={17} /> 품절 제외</button>
        <label className="sort-field">정렬<select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}><option value="relevance">추천·관련도순</option><option value="low">표시가격 낮은순</option><option value="high">표시가격 높은순</option></select></label>
      </div>
      <p className="filtered-count">현재 조건에서 {filtered.length.toLocaleString("ko-KR")}개</p>
      <div className="product-grid results-grid">
        {filtered.slice(0, limit).map((product) => <ProductCard product={product} shopName={shops[product.s]?.name || product.s} key={product.rid} />)}
      </div>
      {filtered.length === 0 && <div className="empty-state"><h2>조건에 맞는 상품이 없어요</h2><p>다른 매장을 선택하거나 품절 제외를 해제해보세요.</p></div>}
      {filtered.length > limit && <div className="load-more"><button type="button" onClick={() => setLimit((value) => value + 36)}>상품 더 보기</button></div>}
    </>
  );
}
