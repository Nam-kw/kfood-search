"use client";

import { Check, ExternalLink, Package, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { LIST_EVENT, LIST_STORAGE_KEY, type Product } from "@/app/lib/catalog";

type ProductCardProps = { product: Product; shopName: string };

const readList = (): Product[] => {
  try {
    return JSON.parse(localStorage.getItem(LIST_STORAGE_KEY) || "[]") as Product[];
  } catch {
    return [];
  }
};

export function ProductCard({ product, shopName }: ProductCardProps) {
  const [added, setAdded] = useState(false);

  useEffect(() => {
    setAdded(readList().some((item) => item.rid === product.rid));
  }, [product.rid]);

  const toggleProduct = () => {
    const current = readList();
    const next = current.some((item) => item.rid === product.rid)
      ? current.filter((item) => item.rid !== product.rid)
      : [...current, product];
    localStorage.setItem(LIST_STORAGE_KEY, JSON.stringify(next));
    setAdded(!added);
    window.dispatchEvent(new Event(LIST_EVENT));
  };

  return (
    <article className={`product-card${product.a === "out_of_stock" ? " is-sold-out" : ""}`}>
      <a className="product-main" href={product.u} target="_blank" rel="noreferrer">
        <div className="product-image">
          <Package size={32} aria-hidden="true" />
          {(product.promo || product.cp) && <span>{product.promo || "SALE"}</span>}
          <span className="external-hint"><ExternalLink size={14} /></span>
        </div>
        <p>{shopName}{product.a === "out_of_stock" ? " · 품절" : ""}</p>
        <h3>{product.n}</h3>
      </a>
      <div className="product-bottom">
        <div><strong>AED {product.p.toFixed(2)}</strong>{product.cp && <del>AED {product.cp.toFixed(2)}</del>}</div>
        <button className={added ? "is-added" : ""} type="button" onClick={toggleProduct} aria-pressed={added} aria-label={`${product.n} ${added ? "구매 목록에서 빼기" : "구매 목록에 담기"}`}>
          {added ? <Check size={17} /> : <Plus size={17} />}
        </button>
      </div>
    </article>
  );
}
