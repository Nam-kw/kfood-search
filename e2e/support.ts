import { expect, type Page } from "@playwright/test";

/**
 * 페이지에서 발생한 콘솔 오류, 처리되지 않은 예외, 5xx 응답을 모읍니다.
 * 지난 장애(내부 링크 전멸, 검색 500)는 빌드와 타입 검사를 통과했고
 * 프로덕션 실행에서만 드러났습니다. 그래서 이 세 신호를 함께 감시합니다.
 */
export const IMAGE_HOST = "images.korea-in-uae.com";

export function watchForFailures(page: Page) {
  const failures: string[] = [];
  const imageFailures: string[] = [];

  /**
   * 이미지 호스트의 실패는 페이지 고장이 아닙니다.
   *
   * 카드에 중립 아이콘이 나오는 것은 설계된 degradation 입니다. 이것을 페이지
   * 실패로 세면 R2 가 잠깐 흔들릴 때 **가격 데이터 push 까지 막힙니다.**
   * 프로젝트 원칙("이미지 실패가 가격 수집을 막지 않는다")과 어긋납니다.
   *
   * 호스트는 `includes` 가 아니라 파싱해서 정확히 비교합니다.
   * `images.korea-in-uae.com.evil.example` 이 통과하면 안 됩니다.
   */
  const record = (url: string, note: string) => {
    let host = "";
    try {
      host = new URL(url).hostname;
    } catch {
      // 상대 URL·빈 문자열은 페이지 쪽 문제로 봅니다.
    }
    (host === IMAGE_HOST ? imageFailures : failures).push(note);
  };

  // 페이지 예외는 거르지 않습니다. 이미지와 무관한 진짜 고장입니다.
  page.on("pageerror", (error) => {
    failures.push(`pageerror: ${error.message}`);
  });

  page.on("console", (message) => {
    if (message.type() !== "error") return;
    record(message.location()?.url ?? "", `console.error: ${message.text()}`);
  });

  page.on("response", (response) => {
    if (response.status() >= 500) {
      record(response.url(), `HTTP ${response.status()}: ${response.url()}`);
    }
  });

  // DNS·연결 실패는 콘솔에도 5xx 에도 안 잡힙니다. 지금까지 감시가 없었습니다.
  // 다만 이번에 차단 판정을 넓히지는 않습니다. 페이지 이동 중 취소된 요청이나
  // 중단된 prefetch 가 ERR_ABORTED 로 들어와 없던 flaky 를 만듭니다.
  page.on("requestfailed", (request) => {
    const reason = request.failure()?.errorText ?? "unknown";
    if (reason.includes("ERR_ABORTED")) return;

    let host = "";
    try {
      host = new URL(request.url()).hostname;
    } catch {
      /* 무시 */
    }
    if (host === IMAGE_HOST) {
      imageFailures.push(`requestfailed: ${request.url()} (${reason})`);
    }
    // 이미지 밖의 요청 실패는 아직 차단 신호로 쓰지 않습니다.
  });

  return {
    failures,
    imageFailures,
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
 * 상품 데이터가 브라우저에 도착할 때까지 기다립니다.
 *
 * 검색·카테고리 결과는 더 이상 SSR 되지 않습니다. 무료 Worker 의 요청당 CPU
 * 10ms 를 넘겨 사이트 전체가 503 이 났고, 전체 인덱스를 서버 번들에서 뺐습니다.
 *
 * **결과 개수로 판정하지 않습니다.** 그러면 정상적인 0건과 아직 안 온 것을
 * 구분하지 못합니다. 컴포넌트가 내보내는 상태를 직접 봅니다.
 */
export async function waitForCatalog(page: Page) {
  await expect(page.locator('.remote-catalog[data-state="ready"]')).toBeVisible();
}

/**
 * 결과 헤더의 "관련 상품 N개" 에서 N을 읽습니다.
 *
 * 주의: `.result-header p` 의 첫 요소는 eyebrow("통합검색")라 숫자가 없습니다.
 * 그리고 문구가 "6개 매장에서 관련 상품 280개" 라서 단순히 첫 숫자를 잡으면
 * 매장 수 6이 걸립니다. 그래서 헤더 전체 텍스트에서 "관련 상품 N개"만 집습니다.
 */
export async function resultCount(page: Page): Promise<number> {
  // 데이터가 오기 전에 읽으면 "불러오는 중" 문구가 잡힙니다.
  if (await page.locator(".remote-catalog").count()) await waitForCatalog(page);
  const text = await page.locator(".result-header").innerText();
  const match = text.match(/(?:관련 )?상품\s*([\d,]+)\s*개/);
  if (!match) {
    throw new Error(`결과 개수를 읽지 못했습니다. 헤더 내용: ${JSON.stringify(text)}`);
  }
  return Number(match[1].replace(/,/g, ""));
}
