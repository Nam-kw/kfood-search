import type { Metadata } from "next";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";

const title = "개인정보 | Korea in UAE";
const description = "Korea in UAE의 개인정보 처리 원칙입니다.";
export const metadata: Metadata = { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };

export default function PrivacyPage() {
  return <div className="site-shell"><SiteHeader /><main className="info-page"><p className="eyebrow">개인정보 처리 원칙</p><h1>로그인 없이 이용해요</h1><p>현재 버전은 회원 계정이나 자체 사용자 데이터베이스를 사용하지 않습니다.</p><div className="info-grid"><section className="info-card"><h2>구매 목록</h2><p>담은 상품은 현재 사용하는 브라우저에만 저장됩니다. 브라우저 데이터를 지우면 목록도 함께 사라집니다.</p></section><section className="info-card"><h2>검색어</h2><p>현재 검색어와 클릭 내역을 자체 서버에 자동 저장하지 않습니다.</p></section><section className="info-card"><h2>외부 매장 이동</h2><p>원래 매장으로 이동한 뒤에는 해당 매장의 개인정보 처리방침과 이용약관이 적용됩니다.</p></section><section className="info-card"><h2>향후 변경</h2><p>분석이나 계정 기능을 추가하면 수집 목적, 보존기간과 이용자 선택권을 먼저 안내합니다.</p></section></div></main><SiteFooter /></div>;
}
