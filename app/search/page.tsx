import type { Metadata } from "next";
import { ArrowLeft, ArrowRight, Search } from "lucide-react";
import homeData from "@/public/data/home.json";
import { RemoteCatalog } from "@/app/components/remote-catalog";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import { reportConfigFromHome } from "@/app/lib/report";

/**
 * 검색 결과는 브라우저가 그린다.
 *
 * 예전에는 search-index.json 을 서버에 정적 import 해서 요청마다 4,926개를
 * 채점했다. 그 import 하나로 **모든 경로**가 모듈 초기화에서 1.3 MB 짜리 JS
 * 객체를 만들었고, 무료 Worker 의 요청당 CPU 10ms 를 넘겨 홈과 /privacy 까지
 * 503 이 났다(2026-08-21).
 *
 * 서버는 껍데기와 메타데이터만 낸다. 결과가 SSR 되지 않는 대가는 알고 있다.
 */
export async function generateMetadata({ searchParams }: { searchParams: Promise<{ q?: string }> }): Promise<Metadata> {
  const query = (await searchParams).q?.trim();
  const title = query ? `‘${query}’ 검색 | Korea in UAE` : "통합검색 | Korea in UAE";
  const description = query ? `UAE 한인마트 6곳에서 ${query} 관련 상품을 검색합니다.` : "한국어와 영어로 UAE 한인마트 6곳의 상품을 함께 검색하세요.";
  return { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };
}

export default async function SearchPage({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const query = ((await searchParams).q || "").trim();
  const reportConfig = reportConfigFromHome(homeData);

  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="inner-page">
        <div className="inner-topbar">
          <a className="back-link" href="/"><ArrowLeft size={17} /> 홈</a>
          <form className="compact-search inner-search" action="/search" role="search"><Search size={18} /><label className="sr-only" htmlFor="result-search">상품 검색</label><input id="result-search" name="q" type="search" defaultValue={query} placeholder="상품 검색" /><button type="submit" aria-label="검색"><ArrowRight size={17} /></button></form>
        </div>
        {query ? (
          <RemoteCatalog
            reportConfig={reportConfig}
            url="/data/search-index.json"
            eyebrow="통합검색"
            title={`‘${query}’ 검색 결과`}
            query={query}
            emptyTitle={`‘${query}’ 검색 결과가 없어요`}
            emptyBody="띄어쓰기를 바꾸거나 한국어·영어의 더 짧은 상품명으로 다시 검색해보세요."
          />
        ) : (
          <>
            <header className="result-header">
              <p className="eyebrow">통합검색</p>
              <h1>상품을 검색해보세요</h1>
              <p>한국어 또는 영어 상품명을 입력하세요.</p>
            </header>
            <div className="empty-state search-empty"><h2>예: 신라면, 고추장, mandu</h2><p>한국어와 영어 별칭을 함께 찾아드려요.</p></div>
          </>
        )}
      </main>
      <SiteFooter />
    </div>
  );
}
