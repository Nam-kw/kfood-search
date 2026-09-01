import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { resultCount, search, watchForFailures } from "./support";

/**
 * 1004 한국어 상품명이 실제 화면에서 동작하는지 브라우저로 확인합니다.
 *
 * 소스 문자열 검사는 보조 수단입니다. 표시 이름을 공통 함수로 모아도, 실제로
 * 카드·구매 목록·신고창에 그 함수가 닿는지는 눌러 봐야 압니다.
 *
 * **상품명이나 개수를 테스트에 박지 않습니다.** 매장 상품은 매일 바뀝니다.
 * 공개 인덱스에서 조건에 맞는 표본을 결정적으로 골라 씁니다.
 */

type Item = {
  rid: string;
  s: string;
  n: string;
  u: string;
  a?: string;
  h?: string;
  c?: string[];
  ln?: Record<string, string>;
};

function pickSample() {
  const index = JSON.parse(
    readFileSync(new URL("../public/data/search-index.json", import.meta.url), "utf8"),
  ) as { items: Item[] };

  const candidates = index.items
    .filter((item) => item.s === "1004" && item.u && item.ln?.ko && item.ln.ko !== item.n)
    // 카테고리 화면에서 찾아야 하므로 `other` 가 아닌 상품을 고릅니다.
    .filter((item) => (item.c || []).some((id) => id && id !== "other"))
    // 기본 화면은 품절과 명시적 논할랄을 감춥니다. 감춰진 상품을 고르면
    // 한국어 이름이 아니라 필터를 시험하게 됩니다.
    .filter((item) => item.a === "in_stock" && item.h !== "non_halal")
    .sort((a, b) => a.rid.localeCompare(b.rid));

  // 표본이 없으면 skip 이 아니라 실패여야 합니다. PR B 의 목적 자체가
  // 성립하지 않은 것이기 때문입니다.
  expect(candidates.length, "1004 에 공개된 한국어 이름이 하나도 없다").toBeGreaterThan(0);
  return { sample: candidates[0], total: candidates.length };
}

const { sample } = pickSample();

/**
 * 표본 카드를 화면에 띄웁니다.
 *
 * 카테고리 화면은 `상품 더 보기` 로 나눠 싣기 때문에 표본이 첫 묶음에 없을
 * 수 있습니다. 검색으로 접근하면 결과가 좁아 확실하고, 실제 사용 흐름과도
 * 같습니다.
 */
async function openSampleCard(page: import("@playwright/test").Page) {
  await search(page, sample.ln!.ko);
  expect(await resultCount(page), "표본 검색 결과").toBeGreaterThan(0);
  const card = page.locator(".product-card").filter({
    has: page.locator(`a[href="${sample.u}"]`),
  }).first();
  await card.scrollIntoViewIfNeeded();
  return card;
}

test.describe("1004 한국어 상품명", () => {
  test("카드에 한국어 이름이 표시되고 기준 이름은 데이터에 남는다", async ({ page }) => {
    const watch = watchForFailures(page);
    const card = await openSampleCard(page);

    await expect(card.locator("h3")).toHaveText(sample.ln!.ko);
    const image = card.locator("img");
    if (await image.count()) {
      await expect(image.first()).toHaveAttribute("alt", sample.ln!.ko);
    }

    // 공개 데이터의 기준 이름은 그대로여야 합니다. 화면 표시만 바뀝니다.
    expect(sample.n).not.toBe(sample.ln!.ko);
    watch.assertClean("한국어 카드");
  });

  test("한국어 이름과 기준 이름 어느 쪽으로 검색해도 같은 상품이 나온다", async ({ page }) => {
    const watch = watchForFailures(page);

    for (const [label, query] of [["한국어", sample.ln!.ko], ["기준", sample.n]] as const) {
      await search(page, query);
      expect(await resultCount(page), `${label} 검색 결과 수`).toBeGreaterThan(0);
      await expect(
        page.locator(`.product-card a[href="${sample.u}"]`).first(),
        `${label} 이름으로 검색했을 때 같은 상품`,
      ).toBeVisible();
    }

    watch.assertClean("한국어·기준 검색");
  });

  test("구매 목록이 새로고침 뒤에도 한국어 이름을 유지한다", async ({ page }) => {
    const watch = watchForFailures(page);
    const card = await openSampleCard(page);
    await card.locator(".product-actions button").click();
    await expect(page.locator(".list-link b")).toHaveText("1");

    await page.goto("/list");
    const row = page.locator(".list-item").filter({ hasText: sample.ln!.ko });
    await expect(row).toHaveCount(1);

    // localStorage 에 담긴 상품이 ln 을 잃으면 여기서 영어로 돌아갑니다.
    await page.reload();
    await expect(page.locator(".list-item").filter({ hasText: sample.ln!.ko })).toHaveCount(1);

    await page.locator(".list-item button").first().click();
    await expect(page.locator(".list-item")).toHaveCount(0);
    watch.assertClean("구매 목록 한국어 이름");
  });

  test("신고창이 같은 한국어 이름을 보여준다", async ({ page }) => {
    // 외부 Turnstile 에 기대지 않습니다. 우리 화면의 연결만 봅니다.
    await page.route("https://challenges.cloudflare.com/**", (route) => route.fulfill({
      contentType: "application/javascript",
      body: "window.turnstile={render:()=>\"e2e-widget\",reset:()=>{}};",
    }));
    const watch = watchForFailures(page);
    const card = await openSampleCard(page);
    await card.getByRole("button", { name: "정보가 잘못됐나요?" }).click();

    const dialog = page.getByRole("dialog", { name: "어떤 정보가 잘못됐나요?" });
    await expect(dialog).toBeVisible();
    await expect(dialog.locator(".report-product")).toContainText(sample.ln!.ko);

    await dialog.getByRole("button", { name: "신고 창 닫기" }).click();
    await expect(dialog).toHaveCount(0);
    watch.assertClean("신고창 한국어 이름");
  });

  test("공개 데이터가 켜진 매장·언어만 담고 있다", async ({ page }) => {
    // 스위치 OFF 는 파이썬 테스트가 바이트 동일성으로 지킵니다. 여기서는
    // 배포되는 실제 파일이 계약을 지키는지 봅니다.
    const response = await page.request.get("/data/search-index.json");
    expect(response.ok()).toBeTruthy();
    const items = ((await response.json()) as { items: Item[] }).items;

    const localized = items.filter((item) => item.ln);
    expect(localized.length).toBeGreaterThan(0);
    expect([...new Set(localized.map((item) => item.s))]).toEqual(["1004"]);
    expect([...new Set(localized.flatMap((item) => Object.keys(item.ln!)))]).toEqual(["ko"]);
    for (const item of localized) {
      expect(item.ln!.ko.trim()).not.toBe("");
      expect(item.ln!.ko).not.toBe(item.n);
    }
  });
});
