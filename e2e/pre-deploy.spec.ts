import { expect, test } from "@playwright/test";
import { resultCount, search, watchForFailures } from "./support";

/**
 * 배포 전 검증 — 넓게. 로컬 프로덕션 서버(minify 켠 빌드) 대상.
 * 지난 장애는 목적지가 200인데 클릭할 때 죽는 문제였습니다.
 * 그래서 HTTP 확인이 아니라 실제 클릭으로 검증합니다.
 */
test.describe("배포 전 전체 검증", () => {
  test("홈의 모든 내부 링크를 클릭해 이동한다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/");

    const hrefs = [
      ...new Set(
        (await page.locator('a[href^="/"]').evaluateAll((links) =>
          links.map((link) => link.getAttribute("href") ?? "")
        )).filter(Boolean)
      )
    ];
    expect(hrefs.length, "홈에 내부 링크가 있어야 함").toBeGreaterThan(5);

    for (const href of hrefs) {
      await page.goto("/");
      await page.locator(`a[href="${href}"]`).first().click();
      await page.waitForLoadState("domcontentloaded");
      const current = new URL(page.url());
      expect(
        `${current.pathname}${current.search}`,
        `${href} 클릭 후 URL이 바뀌지 않음`
      ).toBe(href.split("#")[0]);
    }
    watch.assertClean("내부 링크 클릭");
  });

  test("카테고리 버튼이 상품 목록으로 이동한다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/");
    const categories = page.locator(".category-grid a");
    const count = await categories.count();
    expect(count).toBeGreaterThan(0);

    for (let index = 0; index < count; index += 1) {
      await page.goto("/");
      await page.locator(".category-grid a").nth(index).click();
      await page.waitForURL(/\/category\?c=/);
      await expect(page.locator(".product-card").first()).toBeVisible();
    }
    watch.assertClean("카테고리 이동");
  });

  test("검색 3종이 각각 올바른 화면을 낸다", async ({ page }) => {
    const watch = watchForFailures(page);

    await search(page, "라면");
    expect(await resultCount(page), "라면 결과").toBeGreaterThan(0);

    // 과거 0건이었다가 별칭 추가로 해결된 사례. 건수가 아니라 1개 이상만 계약합니다.
    await search(page, "컵라면");
    expect(await resultCount(page), "컵라면 결과").toBeGreaterThan(0);

    await search(page, "존재하지않는상품xyz123");
    expect(await resultCount(page)).toBe(0);
    await expect(page.locator(".search-no-results")).toBeVisible();

    watch.assertClean("검색 3종");
  });

  test("Hanarum Mart canary 이미지가 R2에서 실제로 표시된다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/search?q=%EC%98%A4%EB%9A%9C%EA%B8%B0");
    await page.locator(".catalog-toolbar select").first().selectOption("hmart");

    const image = page.locator(".product-card img").first();
    await expect(image).toHaveAttribute(
      "src",
      /^https:\/\/images\.korea-in-uae\.com\/images\/hmart\/[a-f0-9]{64}\.webp$/
    );
    await expect.poll(
      () => image.evaluate((element: HTMLImageElement) => element.complete && element.naturalWidth > 0),
      { message: "Hanarum Mart 이미지가 R2에서 로드되어야 함" }
    ).toBe(true);

    watch.assertClean("Hanarum Mart 이미지 canary");
  });

  test("구매 목록 담기·빼기와 매장별 분리가 동작한다", async ({ page }) => {
    const watch = watchForFailures(page);
    // 전체 상품 페이지는 4,800여 개를 한 번에 내려보내므로 카테고리로 검사합니다.
    await page.goto("/category?c=noodles");

    const addButtons = page.locator(".product-card .product-actions button");
    await addButtons.nth(0).click();
    await expect(page.locator(".list-link b")).toHaveText("1");
    await addButtons.nth(1).click();
    await expect(page.locator(".list-link b")).toHaveText("2");

    await page.goto("/list");
    await expect(page.locator(".list-item")).toHaveCount(2);
    // 매장별로 묶여서 보여야 합니다.
    expect(await page.locator(".shop-group").count()).toBeGreaterThan(0);

    // 빼기: 카드 상태가 역전되지 않고 정확히 반영되는지 확인합니다.
    await page.goto("/category?c=noodles");
    await addButtons.nth(0).click();
    await expect(page.locator(".list-link b")).toHaveText("1");
    watch.assertClean("구매 목록");
  });

  test("매장 이동 버튼이 올바른 외부 주소를 가진다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/category?c=noodles");

    const links = page.locator(".product-card .product-actions a");
    const count = Math.min(await links.count(), 20);
    expect(count).toBeGreaterThan(0);

    for (let index = 0; index < count; index += 1) {
      const href = await links.nth(index).getAttribute("href");
      // 외부 사이트를 실제로 열지는 않습니다. 주소 형태만 검사합니다.
      expect(href, "매장 링크가 http(s) 절대주소여야 함").toMatch(/^https?:\/\//);
      await expect(links.nth(index)).toHaveAttribute("target", "_blank");
    }
    watch.assertClean("매장 이동 버튼");
  });
});
