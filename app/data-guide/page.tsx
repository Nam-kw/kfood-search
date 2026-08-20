import type { Metadata } from "next";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";

const title = "데이터 안내 | Korea in UAE";
const description = "Korea in UAE의 상품·가격·재고 데이터 기준을 안내합니다.";
export const metadata: Metadata = { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };

export default function DataGuidePage() {
  return <div className="site-shell"><SiteHeader /><main className="info-page"><p className="eyebrow">신뢰할 수 있는 이용을 위해</p><h1>데이터 안내</h1><p>여러 한인마트의 공개 상품 정보를 하루 한 번 확인해 한곳에서 둘러볼 수 있게 정리합니다.</p><div className="info-grid"><section className="info-card"><h2>표시되는 정보</h2><ul><li>하루 한 번 수집한 시점의 정보이며 실시간이 아닙니다.</li><li>그 사이 매장에서 가격과 재고가 바뀔 수 있습니다.</li><li>상품명, 표시가격, 재고 상태는 각 매장의 공개 페이지 기준입니다.</li><li>표시가격은 상품가입니다. 배송비와 최소 주문금액은 매장 조건에 따라 달라집니다.</li><li>결제 전 최종 정보는 이동한 원래 매장에서 확인해주세요.</li></ul></section><section className="info-card"><h2>가격을 읽는 방법</h2><ul><li>가격순은 각 상품에 표시된 금액만 정렬합니다.</li><li>용량과 묶음 수가 달라 단위가격이나 최저가를 의미하지 않습니다.</li><li>동일 상품·가장 저렴한 매장을 보장하지 않습니다.</li></ul></section><section className="info-card"><h2>갱신 상태</h2><p>매장별 마지막 확인 시각과 fresh·stale·unavailable 상태를 관리합니다. 일부 매장을 확인하지 못한 날은 상단에 안내합니다.</p></section><section className="info-card" id="report"><h2>문의</h2><p>문의사항은 이메일로 보내주세요.</p><p><a href="mailto:ruddhks1214@gmail.com">ruddhks1214@gmail.com</a></p></section></div></main><SiteFooter /></div>;
}
