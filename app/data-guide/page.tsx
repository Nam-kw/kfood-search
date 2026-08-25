import type { Metadata } from "next";
import homeJson from "@/public/data/home.json";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import { formatCheckedAt, type Shops } from "@/app/lib/catalog";

const title = "데이터 안내 | Korea in UAE";
const description = "표시되는 가격과 재고를 어떻게 모으는지 안내합니다.";
export const metadata: Metadata = { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };

const shops = Object.values((homeJson as { shops: Shops }).shops);

export default function DataGuidePage() {
  const lastChecked = shops[0]?.t;

  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="info-page">
        <p className="eyebrow">신뢰할 수 있는 이용을 위해</p>
        <h1>데이터 안내</h1>
        <p>한인마트의 공개 상품 페이지를 모아 한곳에서 둘러볼 수 있게 정리합니다.</p>
        <div className="info-rows">
          <section>
            <h2>수집 시점</h2>
            <p>
              {lastChecked && <><span className="live-value">{formatCheckedAt(lastChecked)} 확인</span>{" "}</>}
              실시간이 아니라 그 사이 매장에서 가격과 재고가 바뀔 수 있어요.
            </p>
          </section>
          <section>
            <h2>표시가격</h2>
            <p>매장이 공개한 상품가입니다. 배송비와 최소 주문금액은 매장 조건에 따라 달라져요.</p>
          </section>
          <section>
            <h2>가격순 정렬</h2>
            <p>표시된 금액만 정렬합니다. 용량과 묶음 수가 서로 달라 단위가격이나 최저가를 뜻하지 않아요.</p>
          </section>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
