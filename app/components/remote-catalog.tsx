"use client";

import { ArrowRight, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { CatalogBrowser } from "./catalog-browser";
import type { HalalView } from "./catalog-browser";
import type { Product, Shops } from "@/app/lib/catalog";
import type { ReportConfig } from "@/app/lib/report";
import { scoreProducts, type AliasGroup } from "@/app/lib/search";

/**
 * 상품 데이터를 **브라우저에서** 받아 목록을 그린다.
 *
 * 서버 번들에 정적 import 하면 어느 경로로 들어와도 모듈 초기화에서 1.3 MB
 * 짜리 JS 객체를 만든다. 무료 Worker 의 요청당 CPU 10ms 를 넘겨 사이트 전체가
 * 503 이 났다(2026-08-21). 데이터는 이미 `/data/**` 로 서비스되고 있어서
 * 빌드를 바꾸지 않고 가를 수 있다.
 *
 * **동적 import 를 쓰지 않는다.** 번들러가 다시 합칠 수 있다. fetch 로 가른다.
 *
 * 상태를 loading·ready·error 로 명시하고 `data-state` 로 노출한다. 결과 개수로
 * 판정하면 **정상적인 0건과 아직 안 온 것을 구분하지 못한다.**
 */
type CatalogFile = { items: Product[]; shops: Shops; aliases?: AliasGroup[] };
type State = "loading" | "ready" | "error";

type RemoteCatalogProps = {
  url: string;
  eyebrow: string;
  title: string;
  /** 주면 검색 모드. 받은 items 를 이 질의로 채점한다. */
  query?: string;
  emptyTitle: string;
  emptyBody: string;
  defaultSort?: "relevance" | "low" | "high";
  defaultHalalView?: HalalView;
  reportConfig?: ReportConfig;
};

export function RemoteCatalog({
  url,
  eyebrow,
  title,
  query,
  emptyTitle,
  emptyBody,
  defaultSort = "relevance",
  defaultHalalView = "exclude",
  reportConfig,
}: RemoteCatalogProps) {
  const [state, setState] = useState<State>("loading");
  const [data, setData] = useState<CatalogFile | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState("loading");

    fetch(url)
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      })
      .then((payload: CatalogFile) => {
        if (cancelled) return;
        setData(payload);
        setState("ready");
      })
      .catch(() => {
        if (!cancelled) setState("error");
      });

    return () => {
      cancelled = true;
    };
  }, [url, attempt]);

  const products = !data
    ? []
    : query === undefined
      ? data.items
      : scoreProducts(data.items, data.aliases || [], query);

  return (
    <div className="remote-catalog" data-state={state}>
      <header className="result-header">
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p>
          {state === "ready"
            ? `6개 매장에서 ${query === undefined ? "" : "관련 "}상품 ${products.length.toLocaleString("ko-KR")}개를 찾았어요.`
            : state === "error"
              ? "상품을 불러오지 못했어요."
              : "상품을 불러오는 중이에요."}
        </p>
      </header>

      {state === "loading" && (
        <div className="catalog-skeleton" aria-live="polite" aria-busy="true">
          <span className="sr-only">상품을 불러오는 중입니다.</span>
        </div>
      )}

      {state === "error" && (
        <div className="empty-state">
          <h2>상품을 불러오지 못했어요</h2>
          <p>연결을 확인하고 다시 시도해주세요.</p>
          <div className="empty-actions">
            <button className="primary-link" type="button" onClick={() => setAttempt((value) => value + 1)}>
              <RefreshCw size={17} /> 다시 시도
            </button>
            <a className="primary-link" href="/">홈으로 <ArrowRight size={17} /></a>
          </div>
        </div>
      )}

      {state === "ready" && products.length > 0 && (
        <>
          <div className="result-note">상품의 용량과 묶음 수가 다를 수 있어요. 가격은 각 상품의 표시가격입니다.</div>
          <CatalogBrowser products={products} shops={data!.shops} defaultSort={defaultSort} defaultHalalView={defaultHalalView} reportConfig={reportConfig} />
        </>
      )}

      {state === "ready" && products.length === 0 && (
        <div className="empty-state search-empty search-no-results">
          <h2>{emptyTitle}</h2>
          <p>{emptyBody}</p>
          <div className="empty-actions">
            <a className="primary-link" href="/">카테고리 둘러보기 <ArrowRight size={17} /></a>
          </div>
        </div>
      )}
    </div>
  );
}
