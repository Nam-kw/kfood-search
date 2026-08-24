import {
  ArrowRight,
  Search,
} from "lucide-react";
import homeJson from "@/public/data/home.json";
import { HomeCategories, type HomeCategory } from "./components/home-categories";
import { SiteFooter } from "./components/site-footer";
import { SiteHeader } from "./components/site-header";
import type { Shops } from "./lib/catalog";

type HomeData = {
  shops: Shops;
  category_definitions: HomeCategory[];
  beta?: {
    classifier_version?: string;
    report_api?: string;
    turnstile_sitekey?: string;
  };
};

const home = homeJson as HomeData;

const formatCheckedAt = (value: string) =>
  new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Dubai",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit"
  }).format(new Date(value));

export default function HomePage() {
  const shops = Object.entries(home.shops);
  const allFresh = shops.every(([, shop]) => shop.st === "fresh");
  const lastChecked = shops[0]?.[1].t;

  return (
    <div className="site-shell">
      <SiteHeader />

      {!allFresh && <div className="service-alert">일부 매장의 최신 데이터를 확인하지 못했어요. 상품 페이지에서 최종 정보를 확인해주세요.</div>}

      <main>
        <section className="home-intro">
          <div className="intro-copy">
            <p className="eyebrow">오늘의 한인마트 둘러보기</p>
            <h1>무엇을 장바구니에<br />담아볼까요?</h1>
            <p>카테고리와 프로모션을 훑어보다 마음에 드는 상품을 발견해보세요.</p>
          </div>
          <form className="compact-search" action="/search" role="search">
            <Search size={18} aria-hidden="true" />
            <label className="sr-only" htmlFor="home-search">상품 검색</label>
            <input id="home-search" name="q" type="search" placeholder="신라면, 고추장, mandu" />
            <button type="submit" aria-label="검색"><ArrowRight size={17} /></button>
          </form>
        </section>

        <section className="content-section categories-section">
          <div className="section-heading">
            <h2>카테고리</h2>
          </div>
          <HomeCategories categories={home.category_definitions} />
        </section>

        <section className="content-section promotions-section">
          <a className="promotion-link" href="/category?promo=1">
            <div><p className="eyebrow">지금 둘러보기</p><h2>할인·프로모션 전체 보기</h2></div>
            <ArrowRight size={18} aria-hidden="true" />
          </a>
        </section>

        <section className="stores-section">
          <div><p className="eyebrow">연결된 매장</p><h2>6곳의 공개 상품을 확인해요</h2></div>
          <div className="store-list">{shops.map(([id, shop]) => <span key={id}>{shop.name}</span>)}</div>
        </section>

        <section className="data-status" aria-label="데이터 상태">
          <div><i className={allFresh ? "status-dot fresh" : "status-dot"} /><strong>{allFresh ? `매장 ${shops.length}곳 정상` : "일부 매장 확인 필요"}</strong>{lastChecked && <span>{formatCheckedAt(lastChecked)} 확인</span>}</div>
          <a href="/data-guide">데이터 안내 <ArrowRight size={15} /></a>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
