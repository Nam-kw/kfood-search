import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { ShoppingList } from "@/app/components/shopping-list";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import type { Shops } from "@/app/lib/catalog";
import indexData from "@/public/data/search-index.json";

const title = "구매 목록 | Korea in UAE";
const description = "담은 상품을 매장별로 나눠 원래 구매처에서 확인하세요.";
export const metadata: Metadata = { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };
const shops = (indexData as unknown as { shops: Shops }).shops;

export default function ListPage() {
  return <div className="site-shell"><SiteHeader /><main className="inner-page"><div className="inner-topbar"><Link className="back-link" href="/"><ArrowLeft size={17} /> 쇼핑 계속하기</Link></div><header className="result-header"><p className="eyebrow">매장별로 정리해요</p><h1>구매 목록</h1><p>결제와 배송은 원래 매장에서 진행됩니다.</p></header><ShoppingList shops={shops} /></main><SiteFooter /></div>;
}
