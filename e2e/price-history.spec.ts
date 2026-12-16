import { expect, test } from "@playwright/test";
import { search, watchForFailures } from "./support";

/**
 * 상품 카드의 "가격 변화 보기".
 *
 * 기록 파일은 매일 바뀌므로 응답을 고정값으로 바꿔 문장과 그래프를 본다.
 * 실제 파일이 열리는지는 smoke 가 배포 뒤에 본다.
 */
test("가격 변화 보기를 누르면 최저가 대비 지금 가격과 그래프가 나온다", async ({ page }) => {
  const watch = watchForFailures(page);
  await search(page, "라면");
  const card = page.locator(".product-card").first();
  const rid = await card.getAttribute("data-rid");
  expect(rid).toBeTruthy();

  let requested = 0;
  await page.route("**/data/price-history/*.json", async (route) => {
    requested += 1;
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        v: 1,
        items: {
          [rid as string]: [["2026-08-18", 10], ["2026-09-01", 8, 10], ["2026-10-01", 12]],
        },
      }),
    });
  });

  const toggle = card.getByRole("button", { name: /가격 변화 보기/ });
  await toggle.click();
  const panel = card.locator(".price-history");
  await expect(panel.locator(".price-history-sentence")).toContainText("가장 쌌던 때는 9월 1일로 AED 8.00까지 내려갔어요");
  await expect(panel.locator(".price-history-sentence")).toContainText("50% 비싸요");
  await expect(panel.locator("svg path")).toHaveCount(1);
  await expect(panel.locator("svg circle")).toHaveCount(3);
  await expect(panel.locator("svg circle.is-sale")).toHaveCount(1);
  await expect(panel.locator("figcaption")).toContainText("최저 AED 8.00 · 최고 AED 12.00");
  expect(requested).toBe(1);

  await card.getByRole("button", { name: /가격 변화 접기/ }).click();
  await expect(panel).toHaveCount(0);
  watch.assertClean("가격 변화");
});

test("가격이 한 번도 안 바뀐 상품은 그래프 없이 한 줄로 알려준다", async ({ page }) => {
  const watch = watchForFailures(page);
  await search(page, "라면");
  const card = page.locator(".product-card").first();
  const rid = await card.getAttribute("data-rid");
  await page.route("**/data/price-history/*.json", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({ v: 1, items: { [rid as string]: [["2026-08-18", 7.5]] } }),
    }),
  );
  await card.getByRole("button", { name: /가격 변화 보기/ }).click();
  await expect(card.locator(".price-history-sentence")).toContainText("AED 7.50에서 바뀐 적이 없어요");
  await expect(card.locator(".price-history svg")).toHaveCount(0);
  watch.assertClean("가격 변화 없음");
});
