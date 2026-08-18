import Link from "next/link";

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <strong>Korea in UAE</strong>
      <p>상품명·표시가격·재고는 각 매장의 공개 페이지 기준입니다. 최종 가격과 배송 조건은 원래 매장에서 확인해주세요.</p>
      <div><Link href="/data-guide">데이터 안내</Link><Link href="/data-guide#report">오류 신고</Link><Link href="/privacy">개인정보</Link></div>
    </footer>
  );
}
