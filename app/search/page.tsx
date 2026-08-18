import type { Metadata } from "next";
import { ArrowLeft, ArrowRight, Search } from "lucide-react";
import { CatalogBrowser } from "@/app/components/catalog-browser";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import type { Product, Shops } from "@/app/lib/catalog";
import indexData from "@/public/data/search-index.json";

type AliasGroup = { syn: string[]; weak?: string[]; categories?: string[] };
const catalog = indexData as unknown as { items: Product[]; shops: Shops; aliases: AliasGroup[] };

const normalize = (value: string) => value.normalize("NFKC").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ q?: string }> }): Promise<Metadata> {
  const query = (await searchParams).q?.trim();
  const title = query ? `‘${query}’ 검색 | Korea in UAE` : "통합검색 | Korea in UAE";
  const description = query ? `UAE 한인마트 6곳에서 ${query} 관련 상품을 검색합니다.` : "한국어와 영어로 UAE 한인마트 6곳의 상품을 함께 검색하세요.";
  return { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };
}

function searchProducts(query: string) {
  const normalized = normalize(query);
  if (!normalized) return [];
  const tokens = normalized.split(" ").filter(Boolean);
  const alias = catalog.aliases.find((group) => group.syn.some((term) => normalize(term) === normalized));
  const synonyms = alias?.syn.map(normalize) || [];

  return catalog.items
    .map((product) => {
      const name = normalize(product.n);
      let score = 0;
      if (name === normalized) score += 160;
      if (name.includes(normalized)) score += 100;
      if (tokens.every((token) => name.includes(token))) score += 70;
      if (synonyms.some((term) => name.includes(term))) score += 55;
      if (alias?.categories?.some((category) => product.c?.includes(category))) score += 12;
      if (product.a === "out_of_stock") score -= 500;
      return { product, score };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.product.rid.localeCompare(b.product.rid))
    .map((entry) => entry.product);
}

export default async function SearchPage({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const params = await searchParams;
  const query = (params.q || "").trim();
  const products = searchProducts(query);

  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="inner-page">
        <div className="inner-topbar">
          <a className="back-link" href="/"><ArrowLeft size={17} /> 홈</a>
          <form className="compact-search inner-search" action="/search" role="search"><Search size={18} /><label className="sr-only" htmlFor="result-search">상품 검색</label><input id="result-search" name="q" type="search" defaultValue={query} placeholder="상품 검색" /><button type="submit" aria-label="검색"><ArrowRight size={17} /></button></form>
        </div>
        <header className="result-header">
          <p className="eyebrow">통합검색</p>
          <h1>{query ? `‘${query}’ 검색 결과` : "상품을 검색해보세요"}</h1>
          <p>{query ? `6개 매장에서 관련 상품 ${products.length.toLocaleString("ko-KR")}개를 찾았어요.` : "한국어 또는 영어 상품명을 입력하세요."}</p>
        </header>
        {query && <div className="result-note">상품의 용량과 묶음 수가 다를 수 있어요. 가격은 각 상품의 표시가격입니다.</div>}
        {query && products.length > 0 && <CatalogBrowser products={products} shops={catalog.shops} />}
        {query && products.length === 0 && (
          <div className="empty-state search-empty search-no-results">
            <h2>‘{query}’ 검색 결과가 없어요</h2>
            <p>띄어쓰기를 바꾸거나 한국어·영어의 더 짧은 상품명으로 다시 검색해보세요.</p>
            <div className="empty-actions">
              <a className="primary-link" href="/">카테고리 둘러보기 <ArrowRight size={17} /></a>
            </div>
          </div>
        )}
        {!query && <div className="empty-state search-empty"><h2>예: 신라면, 고추장, mandu</h2><p>한국어와 영어 별칭을 함께 찾아드려요.</p></div>}
      </main>
      <SiteFooter />
    </div>
  );
}
