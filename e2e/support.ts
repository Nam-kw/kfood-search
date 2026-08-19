import { expect, type Page } from "@playwright/test";

/**
 * 페이지에서 발생한 콘솔 오류, 처리되지 않은 예외, 5xx 응답을 모읍니다.
 * 지난 장애(내부 링크 전멸, 검색 500)는 빌드와 타입 검사를 통과했고
 * 프로덕션 실행에서만 드러났습니다. 그래서 이 세 신호를 함께 감시합니다.
 */
export function watchForFailures(page: Page) {
  const failures: string[] = [];

  page.on("pageerror", (error) => {
    failures.push(`pageerror: ${error.message}`);
  });

  page.on("console", (message) => {
    if (message.type() === "error") {
      failures.push(`console.error: ${message.text()}`);
    }
  });

  page.on("response", (response) => {
    if (response.status() >= 500) {
      failures.push(`HTTP ${response.status()}: ${response.url()}`);
    }
  });

  return {
    failures,
    assertClean(context: string) {
      expect(failures, `${context}에서 브라우저 오류 발생:\n${failures.join("\n")}`).toEqual([]);
    }
  };
}

/**
 * 검색 폼으로 실제 검색을 실행하고 응답 상태까지 확인합니다.
 *
 * 상태를 여기서 못 박아 두면, 서버가 500을 내도 "헤더를 못 읽었다" 같은
 * 엉뚱한 메시지 대신 원인이 바로 드러납니다.
 */
export async function search(page: Page, query: string) {
  await page.goto("/");
  await page.getByRole("searchbox").first().fill(query);

  const [response] = await Promise.all([
    page.waitForResponse((res) => res.url().includes("/search") && res.request().isNavigationRequest()),
    page.getByRole("button", { name: "검색" }).first().click()
  ]);

  expect(response.status(), `‘${query}’ 검색 응답 상태`).toBeLessThan(400);
  await page.waitForURL(/\/search\?/);
}

/**
 * 결과 헤더의 "관련 상품 N개" 에서 N을 읽습니다.
 *
 * 주의: `.result-header p` 의 첫 요소는 eyebrow("통합검색")라 숫자가 없습니다.
 * 그리고 문구가 "6개 매장에서 관련 상품 280개" 라서 단순히 첫 숫자를 잡으면
 * 매장 수 6이 걸립니다. 그래서 헤더 전체 텍스트에서 "관련 상품 N개"만 집습니다.
 */
export async function resultCount(page: Page): Promise<number> {
  const text = await page.locator(".result-header").innerText();
  const match = text.match(/관련 상품\s*([\d,]+)\s*개/);
  if (!match) {
    throw new Error(`결과 개수를 읽지 못했습니다. 헤더 내용: ${JSON.stringify(text)}`);
  }
  return Number(match[1].replace(/,/g, ""));
}
