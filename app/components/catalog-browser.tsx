"use client";

import { Check, Store } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ProductCard } from "./product-card";
import type { Product, Shops } from "@/app/lib/catalog";
import type { ReportConfig } from "@/app/lib/report";

type CatalogBrowserProps = {
  products: Product[];
  shops: Shops;
  defaultSort?: "relevance" | "low" | "high";
  /** 베타에서만 상품 카드에 신고 링크와 접수 설정을 전달한다. */
  reportConfig?: ReportConfig;
};

export function CatalogBrowser({ products, shops, defaultSort = "relevance", reportConfig }: CatalogBrowserProps) {
  const [shop, setShop] = useState("all");
  const [inStockOnly, setInStockOnly] = useState(true);
  const [sort, setSort] = useState(defaultSort);
  const [limit, setLimit] = useState(36);
  // 서버가 활성 상태의 툴바를 먼저 그리고 핸들러는 하이드레이션 뒤에 붙는다.
  // 그 사이 필터·정렬·더 보기 클릭은 조용히 사라진다. 준비될 때까지 잠근다.
  //
  // 이 effect 가 하는 일은 신호뿐이다. 구독할 것도 정리할 것도 없어서
  // 다른 컴포넌트의 effect 와 모양이 다르다.
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);

  const filtered = useMemo(() => {
    const next = products.filter((product) => (shop === "all" || product.s === shop) && (!inStockOnly || product.a !== "out_of_stock"));
    const priceGroup = (product: Product) => product.ps === "valid" ? 0 : product.ps === "explicit_free_promotion" ? 1 : 2;
    if (sort === "low" || sort === "high") next.sort((a, b) => {
      const groupDifference = priceGroup(a) - priceGroup(b);
      if (groupDifference !== 0) return groupDifference;
      if (a.ps === "valid" && b.ps === "valid") {
        const priceDifference = sort === "low" ? a.p - b.p : b.p - a.p;
        if (priceDifference !== 0) return priceDifference;
      }
      return a.rid.localeCompare(b.rid);
    });
    return next;
  }, [products, shop, inStockOnly, sort]);

  return (
    <>
      <div className="catalog-toolbar">
        <label className="filter-field"><Store size={17} aria-hidden="true" /><span className="sr-only">매장</span><select value={shop} disabled={!ready} onChange={(event) => { setShop(event.target.value); setLimit(36); }}><option value="all">모든 매장</option>{Object.entries(shops).map(([id, value]) => <option value={id} key={id}>{value.name}</option>)}</select></label>
        <button className={inStockOnly ? "filter-active" : ""} type="button" aria-pressed={inStockOnly} disabled={!ready} onClick={() => setInStockOnly((value) => !value)}><Check size={17} /> 품절 제외</button>
        <label className="sort-field">정렬<select value={sort} disabled={!ready} onChange={(event) => setSort(event.target.value as typeof sort)}><option value="relevance">추천·관련도순</option><option value="low">표시가격 낮은순</option><option value="high">표시가격 높은순</option></select></label>
      </div>
      <p className="filtered-count">현재 조건에서 {filtered.length.toLocaleString("ko-KR")}개</p>
      <div className="product-grid results-grid">
        {filtered.slice(0, limit).map((product) => <ProductCard product={product} shopName={shops[product.s]?.name || product.s} reportConfig={reportConfig} key={product.rid} />)}
      </div>
      {filtered.length === 0 && <div className="empty-state"><h2>조건에 맞는 상품이 없어요</h2><p>다른 매장을 선택하거나 품절 제외를 해제해보세요.</p></div>}
      {filtered.length > limit && <div className="load-more"><button type="button" disabled={!ready} onClick={() => setLimit((value) => value + 36)}>상품 더 보기</button></div>}
    </>
  );
}
