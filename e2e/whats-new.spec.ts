import { expect, test } from "@playwright/test";
import { watchForFailures } from "./support";

const notice = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "새로 바뀐 점" });

test("처음 열면 새로 바뀐 점이 보이고, 닫으면 다시 안 보인다", async ({ page }) => {
  const watch = watchForFailures(page);
  await page.goto("/");
  await expect(notice(page)).toBeVisible();
  await expect(notice(page).locator("li")).toHaveCount(3);
  await expect(notice(page)).toContainText("가격 변화 보기");

  // 알림이 떠 있어도 검색은 막히지 않는다.
  await page.locator("#home-search").fill("라면");
  await expect(page.locator("#home-search")).toHaveValue("라면");

  await notice(page).getByRole("button", { name: "확인했어요" }).click();
  await expect(notice(page)).toHaveCount(0);

  await page.reload();
  await expect(page.locator(".category-grid a").first()).toBeVisible();
  await expect(notice(page)).toHaveCount(0);

  // 다른 페이지에서도 다시 뜨지 않는다.
  await page.goto("/data-guide");
  await expect(page.locator("h1")).toBeVisible();
  await expect(notice(page)).toHaveCount(0);
  watch.assertClean("새로 바뀐 점");
});

test("예전 버전을 닫은 손님에게는 새 버전이 다시 보이고, X 로도 닫힌다", async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.setItem("korea-in-uae-whats-new-seen", "2000-01-01");
      sessionStorage.setItem("seeded", "1");
    }
  });
  await page.goto("/");
  await expect(notice(page)).toBeVisible();
  await notice(page).getByRole("button", { name: "알림 닫기" }).click();
  await expect(notice(page)).toHaveCount(0);
  await page.reload();
  await expect(page.locator(".category-grid a").first()).toBeVisible();
  await expect(notice(page)).toHaveCount(0);
});
