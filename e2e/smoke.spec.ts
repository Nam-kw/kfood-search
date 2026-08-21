import { expect, test } from "@playwright/test";
import { resultCount, search, watchForFailures } from "./support";

/**
 * 배포 후 스모크 — 좁게.
 * 우리 도메인의 핵심 흐름만 봅니다. 외부 매장 상태나 전체 링크까지 검사하면
 * 정상 배포를 남의 사정으로 롤백하게 됩니다.
 *
 * 배포된 도메인 대상으로 실행:  E2E_BASE_URL=https://korea-in-uae.com npm run test:e2e -- smoke
 */
test.describe("배포 후 스모크", () => {
  test("홈이 열리고 카테고리가 보인다", async ({ page }) => {
    const watch = watchForFailures(page);
    const response = await page.goto("/");
    expect(response?.status()).toBe(200);
    await expect(page.locator(".category-grid a").first()).toBeVisible();
    watch.assertClean("홈");
  });

  test("주요 페이지가 열린다", async ({ page }) => {
    const watch = watchForFailures(page);
    for (const path of ["/living-cost", "/data-guide", "/privacy"]) {
      const response = await page.goto(path);
      expect(response?.status(), `${path} 응답`).toBe(200);
      await expect(page.locator("h1")).toBeVisible();
    }
    watch.assertClean("주요 페이지");
  });

  test("검색에 결과가 나온다", async ({ page }) => {
    const watch = watchForFailures(page);
    await search(page, "라면");
    // 건수를 계약값으로 두지 않습니다. 데이터가 매일 바뀝니다.
    expect(await resultCount(page)).toBeGreaterThan(0);
    await expect(page.locator(".product-card").first()).toBeVisible();
    watch.assertClean("검색");
  });

  test("결과 0건은 전용 화면을 보여준다", async ({ page }) => {
    const watch = watchForFailures(page);
    await search(page, "존재하지않는상품xyz123");
    expect(await resultCount(page)).toBe(0);
    // 필터 툴바가 아니라 검색 전용 안내가 나와야 합니다.
    await expect(page.locator(".search-no-results")).toBeVisible();
    await expect(page.locator(".catalog-toolbar")).toHaveCount(0);
    watch.assertClean("0건 검색");
  });

  /**
   * 하이드레이션 전에는 담기 버튼이 눌리면 안 됩니다.
   *
   * 예전에는 서버 HTML 이 버튼을 활성으로 내보내는데 onClick 은 번들이 붙은 뒤에야
   * 연결돼서, 검색 결과로 이동한 직후 약 1초 동안 클릭이 조용히 사라졌습니다.
   * 브라우저를 띄우지 않고 원본 HTML 을 그대로 봅니다 — 하이드레이션 타이밍에
   * 기대지 않아야 결정적으로 검사됩니다.
   */
  test("서버 HTML 의 담기 버튼은 비활성으로 나온다", async ({ request }) => {
    // 검색·카테고리 결과는 더 이상 SSR 되지 않는다(Worker CPU 한도).
    // 서버가 상품 카드를 내는 곳은 홈의 프로모션이다.
    const html = await (await request.get("/")).text();
    const buttons = html.match(/<button[^>]*>(?:(?!<\/button>)[\s\S])*?구매 목록에 담기/g) ?? [];
    expect(buttons.length, "검색 결과에 담기 버튼이 있어야 함").toBeGreaterThan(0);
    expect(buttons.filter((button) => !button.includes("disabled")), "활성으로 나온 담기 버튼").toEqual([]);
  });

  test("구매 목록에 담긴다", async ({ page }) => {
    const watch = watchForFailures(page);
    await search(page, "라면");
    // sleep 을 넣지 않습니다. Playwright 의 click 은 enabled 가 될 때까지 기다립니다.
    await page.locator(".product-card .product-actions button").first().click();
    await expect(page.locator(".list-link b")).toHaveText("1");
    await page.goto("/list");
    await expect(page.locator(".list-item")).toHaveCount(1);
    watch.assertClean("구매 목록");
  });
});
