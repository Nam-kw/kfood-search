"use client";

import { Check, ChevronDown, ExternalLink, LineChart, Package, Plus, ShoppingCart } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import {
  LIST_EVENT,
  cartAddUrl,
  displayProductName,
  productPriceLabel,
  readStoredList,
  writeStoredList,
  type Product,
} from "@/app/lib/catalog";
import type { ReportConfig } from "@/app/lib/report";

type ProductCardProps = { product: Product; shopName: string; reportConfig?: ReportConfig };

// 가격 변화 그래프도 누른 사람만 받는다. 기록 파일도 그때 상품이 속한 조각 하나만 받는다.
const PriceHistoryPanel = lazy(() => import("./price-history-panel").then((module) => ({
  default: module.PriceHistoryPanel,
})));

// 신고하지 않는 대부분의 방문자에게 폼·Turnstile 코드를 미리 보내지 않는다.
// 조용한 링크를 실제로 눌렀을 때만 별도 청크를 불러온다.
const ProductReportDialog = lazy(() => import("./product-report-dialog").then((module) => ({
  default: module.ProductReportDialog,
})));

export function ProductCard({ product, shopName, reportConfig }: ProductCardProps) {
  const [added, setAdded] = useState(false);
  const [imageFailed, setImageFailed] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  // 서버 HTML 의 버튼은 아직 onClick 이 붙어 있지 않다. 그대로 두면 하이드레이션
  // 전에 누른 클릭이 조용히 사라진다. 검색 결과로 이동한 직후 약 1초가 그 구간이다.
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const update = () => setAdded(readStoredList().some((item) => item.rid === product.rid));
    update();
    setReady(true);
    window.addEventListener(LIST_EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(LIST_EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, [product.rid]);

  const toggleProduct = () => {
    const current = readStoredList();
    const next = current.some((item) => item.rid === product.rid)
      ? current.filter((item) => item.rid !== product.rid)
      : [...current, product];
    writeStoredList(next);
    setAdded(next.some((item) => item.rid === product.rid));
    window.dispatchEvent(new Event(LIST_EVENT));
  };

  // Shopify 매장 재고 상품만. 누르면 원래 매장 사이트의 장바구니에 담기고 장바구니가 열린다.
  const cartUrl = cartAddUrl([product]);

  const badge = product.ps === "explicit_free_promotion"
    ? "특가"
    : product.promo || (product.cp ? "SALE" : undefined);

  return (
    <article className={`product-card${product.a === "out_of_stock" ? " is-sold-out" : ""}`} data-rid={product.rid}>
      <div className="product-main">
        <div className="product-image">
          {product.im ? (
            <img
              src={product.im}
              alt={displayProductName(product)}
              loading="lazy"
              decoding="async"
              onError={(event) => {
                // 파일이 사라졌거나 못 불러오면 아이콘으로 되돌린다.
                event.currentTarget.style.display = "none";
                setImageFailed(true);
              }}
            />
          ) : null}
          {(!product.im || imageFailed) && <Package size={32} aria-hidden="true" />}
          {(badge || product.h === "non_halal") && (
            <div className="product-badges">
              {badge ? <span className="promotion-badge">{badge}</span> : null}
              {product.h === "non_halal" ? <span className="non-halal-badge">논할랄</span> : null}
            </div>
          )}
        </div>
        <p>{shopName}{product.a === "out_of_stock" ? " · 품절" : ""}</p>
        <h3>{displayProductName(product)}</h3>
      </div>
      <div className="product-bottom">
        <strong>{productPriceLabel(product)}</strong>
        {product.ps === "valid" && product.cp && <del>AED {product.cp.toFixed(2)}</del>}
        {product.ps === "explicit_free_promotion" && <small>특가 · 조건은 매장에서 확인</small>}
      </div>
      <div className="product-actions">
        <button className={added ? "is-added" : ""} type="button" onClick={toggleProduct} aria-pressed={added} disabled={!ready}>
          {added ? <Check size={16} /> : <Plus size={16} />}
          {added ? "담김 · 빼기" : "구매 목록에 담기"}
        </button>
        <a href={product.u} target="_blank" rel="noreferrer">매장에서 보기 <ExternalLink size={14} /></a>
        {cartUrl && (
          <a className="cart-add" href={cartUrl} target="_blank" rel="noreferrer">
            <ShoppingCart size={14} /> {shopName} 장바구니에 담기
          </a>
        )}
      </div>
      {historyOpen && (
        <Suspense fallback={<p className="price-history">가격 기록을 불러오는 중이에요…</p>}>
          <PriceHistoryPanel rid={product.rid} />
        </Suspense>
      )}
      <div className="product-extras">
        <button
          className="price-history-toggle"
          type="button"
          onClick={() => setHistoryOpen((open) => !open)}
          aria-expanded={historyOpen}
          disabled={!ready}
        >
          <LineChart size={13} aria-hidden="true" /> 가격 변화 {historyOpen ? "접기" : "보기"}
          <ChevronDown size={12} aria-hidden="true" className={historyOpen ? "is-open" : undefined} />
        </button>
        {/* 베타가 꺼져 있으면 링크와 신고 폼을 모두 렌더하지 않는다. */}
        {reportConfig && (
          <span className="product-report">
            <button type="button" onClick={() => setReportOpen(true)}>정보가 잘못됐나요?</button>
          </span>
        )}
      </div>
      {reportConfig && reportOpen && (
        <Suspense fallback={null}>
          <ProductReportDialog
            product={product}
            shopName={shopName}
            config={reportConfig}
            onClose={() => setReportOpen(false)}
          />
        </Suspense>
      )}
    </article>
  );
}
