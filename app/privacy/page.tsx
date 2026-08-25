import type { Metadata } from "next";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";

const title = "개인정보 | Korea in UAE";
const description = "Korea in UAE의 개인정보 처리 원칙입니다.";
export const metadata: Metadata = { title, description, openGraph: { title, description, images: [] }, twitter: { title, description, images: [] } };

export default function PrivacyPage() {
  return (
    <div className="site-shell">
      <SiteHeader />
      <main className="info-page">
        <p className="eyebrow">개인정보 처리 원칙</p>
        <h1>로그인 없이 이용해요</h1>
        <p>회원가입이 없습니다. 이름·이메일·전화번호를 받지 않고, 검색어와 클릭 내역도 저장하지 않아요.</p>
        <div className="info-rows">
          <section>
            <h2>구매 목록</h2>
            <p>담은 상품은 사용 중인 브라우저에만 저장됩니다. 브라우저 데이터를 지우면 함께 사라져요.</p>
          </section>
          <section>
            <h2>상품 신고</h2>
            <p>신고를 보내면 고른 항목과 남긴 메모가 저장됩니다. 스팸을 막으려고 남기는 접속 기록은 하루 뒤 지워요.</p>
          </section>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
