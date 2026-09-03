import { expect, test, type Page } from "@playwright/test";
import { waitForCatalog, watchForFailures } from "./support";

/**
 * `품절 제외` 토글이 검색 결과에서도 실제로 동작하는지 화면에서 확인합니다.
 *
 * 예전에는 검색기가 품절 상품에 `-500` 을 주고 점수가 남은 것만 돌려줬습니다.
 * 감점이 이름으로 얻을 수 있는 최대 점수보다 커서 사실상 제외였고, 사용자가
 * 토글을 꺼도 상품이 돌아오지 않았습니다. **본인이 끈 필터를 화면이 무시하는
 * 상태였습니다.**
 *
 * 매장 상품은 매일 바뀌므로 응답을 고정 fixture 로 가로챕니다. 상품명이나
 * 개수를 실제 데이터에 기대지 않습니다.
 */

const SHOPS = {
  alpha: { name: "알파마트", t: "fresh", st: "fresh", count: 5 },
  beta: { name: "베타마트", t: "fresh", st: "fresh", count: 5 },
};

type Fixture = { rid: string; s: string; n: string; p: number | null; a: string; c?: string[]; h?: "non_halal"; ln?: Record<string, string> };

/**
 * 표본 구성이 이 시험의 전부입니다.
 *
 * - 재고 있음 비쌈 · 재고 있음 쌈 · 재고 미확인: 모두 `모찌` 에 걸립니다
 * - 품절: **가장 싸고 이름이 가장 정확히** 맞습니다. 그래도 뒤여야 합니다
 * - 무관한 품절: 어떤 조합에서도 나오면 안 됩니다
 * - 품절만 걸리는 별도 검색어(`양갱`)로 빈 화면 흐름을 봅니다
 */
const ITEMS: Fixture[] = [
  { rid: "alpha:1:_", s: "alpha", n: "딸기 모찌 대용량 6개입", p: 21, a: "in_stock" },
  { rid: "alpha:2:_", s: "alpha", n: "찰떡 모찌 아이스", p: 7, a: "in_stock" },
  { rid: "beta:3:_", s: "beta", n: "Mochi Rice Cake", p: 12, a: "unknown", ln: { ko: "모찌 라이스 케이크" } },
  { rid: "beta:4:_", s: "beta", n: "모찌", p: 2, a: "out_of_stock" },
  { rid: "alpha:9:_", s: "alpha", n: "무관한 품절 상품 간장", p: 4, a: "out_of_stock" },
  { rid: "beta:8:_", s: "beta", n: "양갱 5개입", p: 6, a: "out_of_stock" },
];

const MATCHING = ["alpha:1:_", "alpha:2:_", "beta:3:_", "beta:4:_"];
const SOLD_OUT = "beta:4:_";
const UNRELATED = "alpha:9:_";

function catalogue(overrides: Partial<Fixture>[] = []) {
  return {
    items: ITEMS.map((item) => ({
      ...item,
      ps: item.p === null ? "missing" : "valid",
      u: `https://example.test/${item.rid}`,
      ...overrides.find((o) => o.rid === item.rid),
    })),
    shops: SHOPS,
    aliases: [],
  };
}

async function openSearch(page: Page, query: string, overrides: Partial<Fixture>[] = []) {
  await page.route("**/data/search-index.json", (route) => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify(catalogue(overrides)),
  }));
  await page.goto(`/search?q=${encodeURIComponent(query)}`);
  await waitForCatalog(page);
}

const toggle = (page: Page) => page.getByRole("button", { name: "품절 제외" });
const shownRids = async (page: Page) => page.locator('.product-card a[href^="https://example.test/"]')
  .evaluateAll((links) => links.map((link) => (link as HTMLAnchorElement).href.split("/").pop()!));
const shownCount = async (page: Page) =>
  Number((await page.locator(".filtered-count").innerText()).match(/([\d,]+)개/)![1].replace(/,/g, ""));

test("기본은 품절을 감추고, 토글을 끄면 재고 상품 뒤에 보여준다", async ({ page }) => {
  const watch = watchForFailures(page);
  await openSearch(page, "모찌");

  // 켜져 있는 것이 기본이다. 접근성 상태로도 확인한다.
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "true");
  let visible = await shownRids(page);
  expect(visible).not.toContain(SOLD_OUT);
  expect(visible).not.toContain(UNRELATED);
  expect(await shownCount(page)).toBe(visible.length);

  await toggle(page).click();
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");

  visible = await shownRids(page);
  expect(visible).toContain(SOLD_OUT);
  expect(visible).not.toContain(UNRELATED);
  expect(visible.sort()).toEqual([...MATCHING].sort());
  expect(await shownCount(page)).toBe(MATCHING.length);

  // 다시 켜면 사라진다.
  await toggle(page).click();
  expect(await shownRids(page)).not.toContain(SOLD_OUT);
  watch.assertClean("품절 토글");
});

test("품절은 세 가지 정렬 모두에서 마지막이다", async ({ page }) => {
  const watch = watchForFailures(page);
  await openSearch(page, "모찌");
  await toggle(page).click();

  // 품절 상품이 가장 싸다. 가격 낮은순에서도 맨 앞으로 오면 안 된다.
  for (const [label, value] of [["추천·관련도순", "relevance"], ["표시가격 낮은순", "low"], ["표시가격 높은순", "high"]] as const) {
    await page.getByLabel("정렬").selectOption(value);
    const visible = await shownRids(page);
    expect(visible.length, label).toBe(MATCHING.length);
    expect(visible[visible.length - 1], label).toBe(SOLD_OUT);
  }
  watch.assertClean("정렬별 품절 위치");
});

test("품절만 걸리는 검색에서도 툴바가 남아 토글할 수 있다", async ({ page }) => {
  const watch = watchForFailures(page);
  await openSearch(page, "양갱");

  // 곧바로 "검색 결과 없음" 으로 끝나면 사용자가 토글을 만질 기회를 잃는다.
  await expect(toggle(page)).toBeVisible();
  expect(await shownRids(page)).toEqual([]);
  expect(await shownCount(page)).toBe(0);

  await toggle(page).click();
  expect(await shownRids(page)).toEqual(["beta:8:_"]);
  expect(await shownCount(page)).toBe(1);
  watch.assertClean("품절만 걸리는 검색");
});

test("품절·논할랄·매장 필터가 서로를 지우지 않는다", async ({ page }) => {
  const watch = watchForFailures(page);
  // 이 시험에서만 품절 상품을 논할랄로 만든다. 두 필터의 **교집합**을 봐야
  // 하는데, 논할랄 상품이 하나도 없으면 선택창만 바꾸고 아무것도 검증하지
  // 못한다.
  await openSearch(page, "모찌", [{ rid: SOLD_OUT, h: "non_halal" }]);
  await toggle(page).click();
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");

  // 품절은 보여주기로 했지만 논할랄 제외가 기본이라 아직 안 보인다.
  expect(await shownRids(page)).not.toContain(SOLD_OUT);

  await page.getByLabel("논할랄 상품 표시").selectOption("all");
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
  expect(await shownRids(page)).toContain(SOLD_OUT);

  // 매장을 좁혀도 앞의 두 상태가 살아 있어야 한다.
  await page.getByLabel("매장").selectOption("beta");
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
  let visible = await shownRids(page);
  expect(visible).toContain(SOLD_OUT);
  expect(visible.every((rid) => rid.startsWith("beta:"))).toBe(true);
  expect(visible).not.toContain(UNRELATED);

  // 논할랄만 다시 제외하면, 품절 토글은 그대로인데 그 상품만 빠진다.
  await page.getByLabel("논할랄 상품 표시").selectOption("exclude");
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
  expect(await shownRids(page)).not.toContain(SOLD_OUT);

  await page.getByLabel("매장").selectOption("all");
  await page.getByLabel("논할랄 상품 표시").selectOption("all");
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
  visible = await shownRids(page);
  expect(visible.sort()).toEqual([...MATCHING].sort());
  expect(visible).not.toContain(UNRELATED);
  watch.assertClean("필터 조합");
});
