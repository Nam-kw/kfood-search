import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://korea-in-uae.com"),
  title: "Korea in UAE | UAE 한인마트 둘러보기",
  description: "UAE 한인마트 6곳의 상품을 카테고리별로 둘러보고 한국어와 영어로 검색하세요.",
  openGraph: {
    title: "Korea in UAE",
    description: "UAE 한인마트를 한곳에서 둘러보세요.",
    url: "https://korea-in-uae.com/",
    siteName: "Korea in UAE",
    locale: "ko_KR",
    type: "website",
    images: [{ url: "/og.png", width: 1536, height: 1024, alt: "Korea in UAE — UAE 한인마트를 한곳에서" }]
  },
  twitter: {
    card: "summary_large_image",
    title: "Korea in UAE",
    description: "UAE 한인마트를 한곳에서 둘러보세요.",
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
