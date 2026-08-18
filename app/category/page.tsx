import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft, ArrowRight, Search } from "lucide-react";
import { CatalogBrowser } from "@/app/components/catalog-browser";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import { categoryNames, type Product, type Shops } from "@/app/lib/catalog";
import allData from "@/public/data/search-index.json";
import homeData from "@/public/data/home.json";
import chilled from "@/public/data/categories/chilled.json";
import drinks from "@/public/data/categories/drinks.json";
import frozen from "@/public/data/categories/frozen.json";
import household from "@/public/data/categories/household.json";
import kimchiSides from "@/public/data/categories/kimchi-sides.json";
import meatSeafood from "@/public/data/categories/meat-seafood.json";
import noodles from "@/public/data/categories/noodles.json";
import readyMeals from "@/public/data/categories/ready-meals.json";
import riceGrains from "@/public/data/categories/rice-grains.json";
import sauces from "@/public/data/categories/sauces.json";
import seaweed from "@/public/data/categories/seaweed.json";
import snacks from "@/public/data/categories/snacks.json";

type CategoryFile = { items: Product[]; shops: Shops };
const categoryData: Record<string, CategoryFile> = { chilled, drinks, frozen, household, "kimchi-sides": kimchiSides, "meat-seafood": meatSeafood, noodles, "ready-meals": readyMeals, "rice-grains": riceGrains, sauces, seaweed, snacks } as unknown as Record<string, CategoryFile>;
const all = allData as unknown as { items: Product[]; shops: Shops };
const home = homeData as unknown as { promotions: Product[]; shops: Shops };

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ c?: string; promo?: string }> }): Promise<Metadata> {
  const params = await searchParams;
  const label = params.promo === "1" ? "할인·프로모션" : params.c && categoryNames[params.c] ? categoryNames[params.c] : "전체 상품";
  const title = `${label} | Korea in UAE`;
  const description = `UAE 한인마트 6곳의 ${label} 상품을 둘러보세요.`;
  return { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };
}

export default async function CategoryPage({ searchParams }: { searchParams: Promise<{ c?: string; promo?: string }> }) {
  const params = await searchParams;
  const isPromo = params.promo === "1";
  const selected = params.c && categoryData[params.c] ? params.c : undefined;
  const source = isPromo ? { items: home.promotions, shops: home.shops } : selected ? categoryData[selected] : all;
  const title = isPromo ? "할인·프로모션" : selected ? categoryNames[selected] : "전체 상품";

  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="inner-page">
        <div className="inner-topbar">
          <Link className="back-link" href="/"><ArrowLeft size={17} /> 둘러보기</Link>
          <form className="compact-search inner-search" action="/search" role="search"><Search size={18} /><label className="sr-only" htmlFor="category-search">상품 검색</label><input id="category-search" name="q" type="search" placeholder="상품 검색" /><button type="submit" aria-label="검색"><ArrowRight size={17} /></button></form>
        </div>
        <header className="result-header">
          <p className="eyebrow">{isPromo ? "지금 둘러보기" : "카테고리"}</p>
          <h1>{title}</h1>
          <p>6개 매장에서 {source.items.length.toLocaleString("ko-KR")}개 상품을 찾았어요.</p>
        </header>
        <CatalogBrowser products={source.items} shops={source.shops} />
      </main>
      <SiteFooter />
    </div>
  );
}
