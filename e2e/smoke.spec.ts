import { expect, test } from "@playwright/test";
import { resultCount, search, waitForCatalog, watchForFailures } from "./support";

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

  test("새로 바뀐 점 알림이 보이고 닫힌다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/");
    const notice = page.getByRole("region", { name: "새로 바뀐 점" });
    await expect(notice).toBeVisible();
    await notice.getByRole("button", { name: "확인했어요" }).click();
    await expect(notice).toHaveCount(0);
    watch.assertClean("새로 바뀐 점");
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

  test("스크립트 없이 읽히는 가격표와 사이트맵이 열린다", async ({ page, request }) => {
    const watch = watchForFailures(page);
    // 운영(Cloudflare 정적 자산)은 .html 을 확장자 없는 주소로 넘겨 그 주소에서 같은
    // 파일을 준다. 로컬 서버는 .html 주소만 준다. 둘 다 통과하도록 .html 로 연다.
    const response = await page.goto("/prices/noodles.html");
    expect(response?.status()).toBe(200);
    await expect(page.locator("h1")).toContainText("가격");
    expect(await page.locator("table tbody tr").count()).toBeGreaterThan(0);
    expect(await page.locator('script[type="application/ld+json"]').count()).toBe(1);
    for (const path of ["/prices/index.html", "/sitemap.xml", "/robots.txt", "/llms.txt"]) {
      const file = await request.get(path);
      expect(file.status(), `${path} 응답`).toBe(200);
    }
    watch.assertClean("가격표");
  });

  test("검색에 결과가 나온다", async ({ page }) => {
    const watch = watchForFailures(page);
    await search(page, "라면");
    // 건수를 계약값으로 두지 않습니다. 데이터가 매일 바뀝니다.
    expect(await resultCount(page)).toBeGreaterThan(0);
    await expect(page.locator(".product-card").first()).toBeVisible();
    watch.assertClean("검색");
  });

  test("가격 변화 기록이 열린다", async ({ page }) => {
    const watch = watchForFailures(page);
    await search(page, "라면");
    const card = page.locator(".product-card").first();
    await card.getByRole("button", { name: /가격 변화 보기/ }).click();
    // 상품마다 기록 길이가 다르므로 문장 내용은 보지 않는다. 불러오기 실패만 아니면 된다.
    await expect(card.locator(".price-history")).toBeVisible();
    await expect(card.locator(".price-history")).not.toContainText("불러오는 중");
    await expect(card.locator(".price-history")).not.toContainText("불러오지 못했어요");
    watch.assertClean("가격 변화 기록");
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

  test("할인·프로모션 전체 목록이 열린다", async ({ page }) => {
    const watch = watchForFailures(page);
    const response = await page.goto("/category?promo=1");
    expect(response?.status()).toBe(200);
    await waitForCatalog(page);
    await expect(page.locator('.remote-catalog[data-state="ready"]')).toBeVisible();
    watch.assertClean("할인·프로모션");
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
