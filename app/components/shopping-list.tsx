"use client";

import Link from "next/link";
import { ArrowRight, ExternalLink, Package, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { LIST_EVENT, LIST_STORAGE_KEY, type Product, type Shops } from "@/app/lib/catalog";

export function ShoppingList({ shops }: { shops: Shops }) {
  const [items, setItems] = useState<Product[]>([]);
  const [ready, setReady] = useState(false);
  const [steps, setSteps] = useState<Record<string, number>>({});

  useEffect(() => {
    try { setItems(JSON.parse(localStorage.getItem(LIST_STORAGE_KEY) || "[]") as Product[]); } catch { setItems([]); }
    setReady(true);
  }, []);

  const groups = useMemo(() => Object.entries(items.reduce<Record<string, Product[]>>((acc, item) => { (acc[item.s] ||= []).push(item); return acc; }, {})), [items]);
  const total = items.reduce((sum, item) => sum + item.p, 0);

  const save = (next: Product[]) => {
    setItems(next);
    localStorage.setItem(LIST_STORAGE_KEY, JSON.stringify(next));
    window.dispatchEvent(new Event(LIST_EVENT));
  };

  const openNext = (shopId: string, products: Product[]) => {
    const index = steps[shopId] || 0;
    window.open(products[index].u, "_blank", "noopener,noreferrer");
    setSteps((current) => ({ ...current, [shopId]: Math.min(index + 1, products.length - 1) }));
  };

  if (!ready) return <div className="list-loading">구매 목록을 불러오는 중이에요.</div>;
  if (items.length === 0) return <div className="empty-state list-empty"><ShoppingBasketIcon /><h2>아직 담은 상품이 없어요</h2><p>카테고리나 검색 결과에서 상품을 담아보세요.</p><Link className="primary-link" href="/">상품 둘러보기 <ArrowRight size={17} /></Link></div>;

  return (
    <div className="shopping-layout">
      <div className="shop-groups">
        {groups.map(([shopId, products]) => {
          const subtotal = products.reduce((sum, product) => sum + product.p, 0);
          const currentStep = steps[shopId] || 0;
          return (
            <section className="shop-group" key={shopId}>
              <header><div><h2>{shops[shopId]?.name || shopId}</h2><p>상품 {products.length}개 · 표시가격 소계 AED {subtotal.toFixed(2)}</p></div><a href={products[0].u} target="_blank" rel="noreferrer">매장 상품 열기 <ExternalLink size={15} /></a></header>
              {products.map((product) => <article className="list-item" key={product.rid}><div className="list-image"><Package size={22} /></div><div><h3>{product.n}</h3><p>AED {product.p.toFixed(2)}</p></div><button type="button" aria-label={`${product.n} 삭제`} onClick={() => save(items.filter((item) => item.rid !== product.rid))}><Trash2 size={17} /></button></article>)}
              <div className="shop-action"><p>상품을 하나씩 열어 원래 매장에서 장바구니에 담아주세요.</p><button type="button" onClick={() => openNext(shopId, products)}>{currentStep === 0 ? "첫 상품 열기" : `다음 상품 열기 (${currentStep + 1}/${products.length})`} <ArrowRight size={16} /></button></div>
            </section>
          );
        })}
      </div>
      <aside className="list-summary"><p className="eyebrow">목록 요약</p><dl><div><dt>상품</dt><dd>{items.length}개</dd></div><div><dt>매장</dt><dd>{groups.length}곳</dd></div><div><dt>표시가격 합계</dt><dd>AED {total.toFixed(2)}</dd></div></dl><p>배송비, 최소 주문금액, 옵션은 포함되지 않았어요. 결제와 배송은 각 매장에서 진행됩니다.</p></aside>
    </div>
  );
}

function ShoppingBasketIcon() {
  return <div className="empty-icon"><Package size={28} /></div>;
}
