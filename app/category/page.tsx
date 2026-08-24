import type { Metadata } from "next";
import { ArrowLeft, ArrowRight, Search } from "lucide-react";
import { ProductCard } from "@/app/components/product-card";
import { RemoteCatalog } from "@/app/components/remote-catalog";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import type { Product, Shops } from "@/app/lib/catalog";
import { reportConfigFromHome } from "@/app/lib/report";
import homeData from "@/public/data/home.json";

/**
 * 카테고리 상품은 브라우저가 받는다.
 *
 * 예전에는 전체 인덱스(1.3 MB)와 카테고리 12개(합본 1.2 MB)를 전부 서버에
 * 정적 import 했다. 그 비용을 **모든 경로**가 냈고 무료 Worker 의 요청당 CPU
 * 10ms 를 넘겨 사이트 전체가 503 이 났다(2026-08-21).
 *
 * 여기 남는 것은 home.json(34 KB)뿐이다. 프로모션은 그 안에 이미 있어서 서버가
 * 그대로 그린다.
 */
type HomeFile = { shops: Shops; promotions: Product[]; category_definitions: { id: string; ko: string }[] };
const home = homeData as unknown as HomeFile;

/**
 * `c` 를 그대로 경로에 넣지 않는다. 정의된 카테고리 목록에 있을 때만 통과시킨다.
 * 임의 문자열이 fetch 경로로 들어가면 안 된다.
 */
const allowedCategories = new Set(home.category_definitions.map((entry) => entry.id));
const categoryNames = new Map(home.category_definitions.map((entry) => [entry.id, entry.ko]));
const resolveCategory = (value?: string) => (value && allowedCategories.has(value) ? value : undefined);
const categoryLabel = (id: string) => categoryNames.get(id) || id;

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ c?: string; promo?: string }> }): Promise<Metadata> {
  const params = await searchParams;
  const selected = resolveCategory(params.c);
  const label = params.promo === "1" ? "할인·프로모션" : selected ? categoryLabel(selected) : "카테고리";
  const title = `${label} | Korea in UAE`;
  const description = `UAE 한인마트 6곳의 ${label} 상품을 둘러보세요.`;
  return { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };
}

export default async function CategoryPage({ searchParams }: { searchParams: Promise<{ c?: string; promo?: string }> }) {
  const params = await searchParams;
  const isPromo = params.promo === "1";
  const selected = resolveCategory(params.c);
  const reportConfig = reportConfigFromHome(homeData);

  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="inner-page">
        <div className="inner-topbar">
          <a className="back-link" href="/"><ArrowLeft size={17} /> 둘러보기</a>
          <form className="compact-search inner-search" action="/search" role="search"><Search size={18} /><label className="sr-only" htmlFor="category-search">상품 검색</label><input id="category-search" name="q" type="search" placeholder="상품 검색" /><button type="submit" aria-label="검색"><ArrowRight size={17} /></button></form>
        </div>

        {isPromo && (
          <>
            <header className="result-header">
              <p className="eyebrow">지금 둘러보기</p>
              <h1>할인·프로모션</h1>
              <p>6개 매장에서 상품 {home.promotions.length.toLocaleString("ko-KR")}개를 찾았어요.</p>
            </header>
            <div className="product-grid results-grid">
              {home.promotions.map((product) => (
                <ProductCard product={product} shopName={home.shops[product.s]?.name || product.s} reportConfig={reportConfig} key={product.rid} />
              ))}
            </div>
          </>
        )}

        {!isPromo && selected && (
          <RemoteCatalog
            reportConfig={reportConfig}
            url={`/data/categories/${selected}.json`}
            eyebrow="카테고리"
            title={categoryLabel(selected)}
            emptyTitle="이 카테고리에 상품이 없어요"
            emptyBody="다른 카테고리를 둘러보세요."
          />
        )}

        {/*
          파라미터가 없으면 4,926개를 한 화면에 나열하지 않는다. 가장 무거운데
          쓸모가 가장 적었다. 카테고리를 고르게 한다.
        */}
        {!isPromo && !selected && (
          <>
            <header className="result-header">
              <p className="eyebrow">카테고리</p>
              <h1>무엇을 찾으세요?</h1>
              <p>카테고리를 고르면 6개 매장의 상품을 함께 보여드려요.</p>
            </header>
            <div className="category-grid">
              {home.category_definitions.map((category) => (
                <a href={`/category?c=${category.id}`} key={category.id}>
                  <span>{category.ko}</span>
                </a>
              ))}
            </div>
          </>
        )}
      </main>
      <SiteFooter />
    </div>
  );
}
