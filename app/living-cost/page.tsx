import type { Metadata } from "next";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";

const title = "생활물가 | Korea in UAE";
const description = "UAE 연료와 필수 생필품, 한인마트 물가지수를 준비하고 있습니다.";
export const metadata: Metadata = { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };

export default function LivingCostPage() {
  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="info-page">
        <p className="eyebrow">준비 중인 작은 서비스</p>
        <h1>UAE 생활물가</h1>
        <p>공식 출처와 쌓인 한인마트 데이터로 자주 필요한 가격 흐름을 보여줄 예정입니다.</p>
        <div className="info-rows">
          <section>
            <h2>연료 가격</h2>
            <p>UAE 공식 월별 휘발유·디젤 가격과 최근 변화를 제공합니다.</p>
          </section>
          <section>
            <h2>필수 생필품</h2>
            <p>MOET 공식 플랫폼에 공개된 필수 품목 범위 안에서 가격을 추적합니다.</p>
          </section>
          <section>
            <h2>한인마트 물가지수</h2>
            <p>같은 매장·같은 상품의 가격 변화를 모아 실험 지수로 공개합니다.</p>
          </section>
          <section>
            <h2>현재 상태</h2>
            <p>출처와 과거 데이터의 연속성을 확인한 뒤 차례로 공개합니다.</p>
          </section>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
