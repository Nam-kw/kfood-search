import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://korea-in-uae.com"),
  title: "Korea in UAE | UAE 한인마트 둘러보기",
  description: "매장별 가격을 한눈에. UAE 한인마트 6곳 통합 검색.",
  openGraph: {
    title: "UAE 한인마트, 한 번에 둘러보기",
    description: "매장별 가격을 한눈에. 6곳 통합 검색.",
    url: "https://korea-in-uae.com/",
    siteName: "Korea in UAE",
    locale: "ko_KR",
    type: "website",
    images: [{ url: "/og.png", width: 1200, height: 630, alt: "UAE 한인마트 6곳을 한 번에 둘러보기" }]
  },
  twitter: {
    card: "summary_large_image",
    title: "UAE 한인마트, 한 번에 둘러보기",
    description: "매장별 가격을 한눈에. 6곳 통합 검색.",
    images: ["/og.png"]
  }
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
