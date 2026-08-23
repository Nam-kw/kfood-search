import type { Metadata } from "next";
import homeData from "@/public/data/home.json";
import { SiteFooter } from "@/app/components/site-footer";
import { SiteHeader } from "@/app/components/site-header";
import { ReportForm } from "./report-form";

export const metadata: Metadata = {
  title: "정보 수정 제안",
  // 접수 페이지는 검색 결과에 나올 이유가 없다.
  robots: { index: false, follow: false },
};

type Beta = { classifier_version?: string; report_api?: string; turnstile_sitekey?: string };

export default async function ReportPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const beta = (homeData as { beta?: Beta }).beta;
  // 베타가 꺼져 있으면 주소를 직접 쳐도 들어올 수 없다. 링크만 숨기는 것으로는
  // 부족하다 — 접수 창구가 없는데 폼이 열리면 신고가 조용히 사라진다.
  // 접수 주소나 sitekey 가 없으면 폼을 열지 않는다. 열어도 제출이 실패한다.
  if (!beta?.report_api || !beta?.turnstile_sitekey) {
    return (
      <>
        <SiteHeader />
        <main className="page">
          <h1>준비 중이에요</h1>
          <p>정보 수정 제안은 아직 열리지 않았습니다.</p>
          <p><a href="/">홈으로</a></p>
        </main>
        <SiteFooter />
      </>
    );
  }

  const params = await searchParams;
  const raw = params.rid;
  const rid = (Array.isArray(raw) ? raw[0] : raw) || "";

  return (
    <>
      <SiteHeader />
      <main className="page">
        <h1>정보 수정 제안</h1>
        <ReportForm
          rid={rid}
          endpoint={beta.report_api}
          sitekey={beta.turnstile_sitekey}
          classifierVersion={beta.classifier_version || ""}
          categories={homeData.category_definitions}
        />
      </main>
      <SiteFooter />
    </>
  );
}
