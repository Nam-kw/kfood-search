import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { IMAGE_HOST, resultCount, search, waitForCatalog, watchForFailures } from "./support";

/**
 * 카드에 표시된 유효 가격을 순서대로 읽습니다.
 *
 * 가격이 없는 상품("가격은 매장에서 확인" 등)은 정렬에서 항상 뒤로 밀리므로
 * 선두의 연속 구간만 취합니다. 상품명을 고정하지 않아 데이터가 바뀌어도 삽니다.
 */
async function validPrices(page: Page): Promise<number[]> {
  const labels = await page.locator(".product-card .product-bottom strong").allInnerTexts();
  const prices: number[] = [];
  for (const label of labels) {
    const match = label.match(/^AED\s([\d.]+)$/);
    if (!match) break;
    prices.push(Number(match[1]));
  }
  return prices;
}


/**
 * 배포 전 검증 — 넓게. 로컬 프로덕션 서버(minify 켠 빌드) 대상.
 * 지난 장애는 목적지가 200인데 클릭할 때 죽는 문제였습니다.
 * 그래서 HTTP 확인이 아니라 실제 클릭으로 검증합니다.
 */
test.describe("배포 전 전체 검증", () => {
  test("링크 미리보기 문구와 이미지는 채팅앱 규격으로 제공된다", async ({ request }) => {
    const response = await request.get("/");
    expect(response.ok()).toBe(true);
    const html = await response.text();
    expect(html).toContain('<meta property="og:title" content="UAE 한인마트, 한 번에 둘러보기"');
    expect(html).toContain('<meta property="og:description" content="매장별 가격을 한눈에. 6곳 통합 검색."');
    expect(html).toContain('<meta property="og:image" content="https://korea-in-uae.com/og.png"');
    expect(html).toContain('<meta property="og:image:width" content="1200"');
    expect(html).toContain('<meta property="og:image:height" content="630"');

    const imageResponse = await request.get("/og.png");
    expect(imageResponse.ok()).toBe(true);
    expect(imageResponse.headers()["content-type"]).toContain("image/png");
    const image = await imageResponse.body();
    expect(image.byteLength, "채팅앱이 내려받기 쉬운 크기여야 함").toBeLessThan(300_000);
    expect(image.readUInt32BE(16), "PNG 너비").toBe(1200);
    expect(image.readUInt32BE(20), "PNG 높이").toBe(630);
  });

  test("홈의 카테고리 펼치기 버튼은 하이드레이션 전 잠겨 있다", async ({ request }) => {
    const response = await request.get("/");
    expect(response.ok()).toBe(true);
    const html = await response.text();
    expect(html).toMatch(/<button[^>]*class="category-more-toggle"[^>]*disabled/);
  });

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
      const link = page.locator(`a[href="${href}"]`).first();
      if (!(await link.isVisible())) await page.locator(".category-more-toggle").click();
      await link.click();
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
      const link = page.locator(".category-grid a").nth(index);
      if (!(await link.isVisible())) await page.locator(".category-more-toggle").click();
      await link.click();
      await page.waitForURL(/\/category\?c=/);
      await expect(page.locator(".product-card").first()).toBeVisible();
    }
    watch.assertClean("카테고리 이동");
  });

  test("홈에서 주요 카테고리만 보이고 나머지는 같은 자리에서 펼쳐진다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/");

    await expect(page.locator(".featured-categories a")).toHaveCount(8);
    await expect(page.locator(".additional-categories a").first()).toBeHidden();
    const before = new URL(page.url()).pathname;

    await page.locator(".category-more-toggle").click();
    await expect(page.locator(".category-more-toggle")).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator(".additional-categories a").first()).toBeVisible();
    const lastCategory = await page.locator(".additional-categories a").last().boundingBox();
    const collapseControl = await page.locator(".category-more-toggle").boundingBox();
    expect(lastCategory, "마지막 추가 카테고리의 위치를 읽을 수 있어야 함").not.toBeNull();
    expect(collapseControl, "접기 버튼의 위치를 읽을 수 있어야 함").not.toBeNull();
    expect(
      collapseControl!.y,
      "카테고리 접기는 펼쳐진 모든 카테고리 카드 아래에 있어야 함"
    ).toBeGreaterThan(lastCategory!.y + lastCategory!.height);
    expect(new URL(page.url()).pathname).toBe(before);

    watch.assertClean("카테고리 펼치기");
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

  test("특정 상품 검색이 카테고리 전체를 데려오지 않는다", async ({ page }) => {
    // 별칭의 카테고리 가산점만으로 결과에 들어오던 버그. `신라면` 이 재고 있는
    // 면류 192개를 전부 데려왔다.
    //
    // 건수를 못 박지 않는다. 매장 재고에 따라 매일 바뀐다. 검사할 것은
    // '나온 결과가 질의와 실제로 관계있다' 이다.
    const watch = watchForFailures(page);

    await search(page, "신라면");
    expect(await resultCount(page), "신라면 결과").toBeGreaterThan(0);

    const names = await page.locator(".product-card h3").allInnerTexts();
    for (const name of names) {
      expect(name.toLowerCase(), "신라면 검색 결과에 섞인 상품").toMatch(/신라면|shin/);
    }

    watch.assertClean("특정 상품 검색");
  });

  test("띄어쓰기가 검색 결과를 바꾸지 않는다", async ({ page }) => {
    // 매장마다 같은 상품을 `초코 하임` 과 `화이트하임` 으로 다르게 적는다.
    // `초코하임` 이 0건이던 실제 제보에서 나온 계약이다.
    //
    // 건수를 못 박지 않는다. 매장이 이 상품을 그만 팔면 양쪽 다 0 이 되고
    // 테스트는 그대로 통과해야 한다. 검사할 것은 '두 형태가 같다' 이다.
    const watch = watchForFailures(page);

    await search(page, "초코 하임");
    const spaced = await resultCount(page);

    await search(page, "초코하임");
    expect(await resultCount(page), "띄어쓰기만 다른 검색어").toBe(spaced);

    watch.assertClean("띄어쓰기 검색");
  });

  test("이미지 주소가 R2 규칙을 따른다", async ({ page }) => {
    // 네트워크에 기대지 않습니다. 실제 로드 확인은 image-health 가 합니다.
    const watch = watchForFailures(page);
    await page.goto("/search?q=%EC%98%A4%EB%9A%9C%EA%B8%B0");
    await waitForCatalog(page);
    await page.locator(".catalog-toolbar select").first().selectOption("hmart");

    await expect(page.locator(".product-card img").first()).toHaveAttribute(
      "src",
      /^https:\/\/images\.korea-in-uae\.com\/images\/hmart\/[a-f0-9]{64}\.webp$/
    );

    watch.assertClean("이미지 주소 규칙");
  });

  test("R2가 죽어도 화면과 검증이 계속 동작한다", async ({ page }) => {
    /**
     * 이미지 장애가 가격 데이터 갱신을 막지 않는다 — 그 계약의 회귀 테스트입니다.
     *
     * 예전에는 `watchForFailures` 가 이미지 로드 실패를 페이지 오류로 세서,
     * R2 가 흔들리면 `assertClean` 을 부르는 11곳이 전부 무너졌습니다.
     * 검색·카테고리·구매목록까지 함께 빨개져 일일 수집 push 가 막혔습니다.
     *
     * OS 로 도메인을 막는 수동 확인 대신 여기서 끊습니다. 그래야 다음에 누가
     * 결합을 되살려도 이 테스트가 잡습니다.
     */
    await page.route(`https://${IMAGE_HOST}/**`, (route) => route.abort("failed"));
    const watch = watchForFailures(page);

    await page.goto("/search?q=%EC%98%A4%EB%9A%9C%EA%B8%B0");
    await waitForCatalog(page);
    await page.locator(".catalog-toolbar select").first().selectOption("hmart");

    // lazy loading 탓에 요청이 아예 없으면 "R2 를 끊고도 정상" 이 아니라
    // 애초에 R2 를 부르지 않은 가짜 초록불입니다. 스크롤해서 깨웁니다.
    const card = page.locator(".product-card").first();
    await card.scrollIntoViewIfNeeded();
    await expect
      .poll(() => watch.imageFailures.length, {
        message: "R2 요청이 실제로 일어나고 실패해야 검증이 성립합니다"
      })
      .toBeGreaterThan(0);

    // 사진 자리는 중립 아이콘으로 대체되고, 나머지 기능은 그대로여야 합니다.
    await expect(card.locator(".product-image svg")).toBeVisible();
    expect(await resultCount(page), "R2 차단 중 검색 결과").toBeGreaterThan(0);
    await card.locator(".product-actions button").first().click();
    await expect(page.locator(".list-link b")).toHaveText("1");

    watch.assertClean("R2 차단 중 화면");
  });

  /**
   * 툴바와 메뉴 버튼도 하이드레이션 전에는 눌리면 안 됩니다.
   *
   * 구매 버튼과 같은 공백입니다. 서버가 활성 상태로 그린 컨트롤을 핸들러가
   * 붙기 전에 누르면 아무 일도 일어나지 않습니다. 브라우저를 띄우지 않고
   * 원본 HTML 을 봅니다 — 하이드레이션 타이밍에 기대면 결정적이지 않습니다.
   */
  test("상단의 준비 중 메뉴는 화면에 노출하지 않는다", async ({ request }) => {
    // 툴바는 이제 서버 HTML 에 없다. 상품 데이터를 브라우저가 받은 뒤에 그려지므로
    // 나타나는 시점에 이미 하이드레이션이 끝나 있다. 아래 "이동 직후" 테스트가
    // 실제 조작으로 그것을 확인한다.
    //
    const html = await (await request.get("/category?c=noodles")).text();
    expect(html).not.toContain("catalog-toolbar");
    const header = html.match(/<header class="site-header">.*?<\/header>/)?.[0] ?? "";
    expect(header, "서버 HTML 에 헤더가 있어야 함").not.toBe("");
    expect(header).not.toContain("생활물가");
    expect(header).not.toContain("데이터 안내");
    expect(header).not.toContain("menu-button");
  });

  test("이동 직후 바로 눌러도 필터·정렬·더 보기가 동작한다", async ({ page }) => {
    const watch = watchForFailures(page);
    // 36개를 넘겨야 "상품 더 보기" 가 나옵니다. 라면은 실측 280건대입니다.
    await search(page, "라면");
    // 결과는 브라우저가 받아 그립니다. 개수가 아니라 상태를 기다립니다 —
    // 개수로 판정하면 정상적인 0건과 아직 안 온 것을 구분하지 못합니다.
    await waitForCatalog(page);
    // sleep 을 넣지 않습니다. Playwright 는 enabled 가 될 때까지 기다립니다.

    const shopSelect = page.getByRole("combobox", { name: "매장" });
    await expect(shopSelect).toHaveValue("all");
    await expect(page.locator(".shop-filter svg")).toHaveCount(0);

    const cards = page.locator(".product-card");
    const before = await cards.count();
    expect(before, "더 보기가 나오려면 첫 화면이 가득 차야 함").toBe(36);

    // 더 보기 — 카드가 실제로 늘어야 합니다.
    await page.locator(".load-more button").click();
    await expect.poll(() => cards.count(), { message: "더 보기 후 카드 수" }).toBeGreaterThan(before);

    // 매장 필터 — 개수가 아니라 남은 카드가 전부 그 매장인지 봅니다.
    await shopSelect.selectOption("hmart");
    await expect(cards.first()).toContainText("Hanarum Mart");
    const shops = await page.locator(".product-card .product-main p").allInnerTexts();
    expect(shops.length, "필터 후 카드").toBeGreaterThan(0);
    expect(shops.filter((shop) => !shop.startsWith("Hanarum Mart")), "다른 매장 카드").toEqual([]);

    // 가격 정렬 — 특정 상품이 아니라 표시된 유효 가격의 순서를 봅니다.
    await page.locator(".catalog-toolbar select").last().selectOption("low");
    await expect.poll(async () => (await validPrices(page))[0]).toBeDefined();
    const ascending = await validPrices(page);
    expect(ascending.length, "유효 가격 카드").toBeGreaterThan(1);
    expect(ascending, "낮은순 정렬").toEqual([...ascending].sort((a, b) => a - b));

    await page.locator(".catalog-toolbar select").last().selectOption("high");
    await expect.poll(async () => (await validPrices(page))[0]).toBe(Math.max(...ascending));
    const descending = await validPrices(page);
    expect(descending, "높은순 정렬").toEqual([...descending].sort((a, b) => b - a));

    // 품절 제외 토글도 같은 구간에서 눌립니다.
    await page.locator(".catalog-toolbar button").click();
    await expect(page.locator(".catalog-toolbar button")).toHaveAttribute("aria-pressed", "false");

    watch.assertClean("툴바 즉시 조작");
  });

  test("명시적 논할랄 상품은 기본 제외되고 선택하면 배지가 보인다", async ({ page }) => {
    const watch = watchForFailures(page);
    await search(page, "pork");
    await waitForCatalog(page);

    const cards = page.locator(".product-card");
    const halalSelect = page.getByRole("combobox", { name: "논할랄 상품 표시" });
    await expect(halalSelect).toHaveValue("exclude");
    await expect(page.locator(".non-halal-badge")).toHaveCount(0);

    await halalSelect.selectOption("only");
    await expect.poll(() => cards.count(), { message: "논할랄만 선택한 결과" }).toBeGreaterThan(0);
    await expect(page.locator(".non-halal-badge")).toHaveCount(await cards.count());

    await halalSelect.selectOption("all");
    await expect.poll(() => cards.count(), { message: "전체 상품으로 되돌린 결과" }).toBeGreaterThan(0);
    await expect(page.locator(".halal-filter-note")).toContainText("할랄 인증 상품이라는 뜻은 아니에요");

    watch.assertClean("논할랄 필터와 배지");
  });

  test("논할랄 카테고리는 기존 카테고리를 유지한 상품을 함께 보여준다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/category?c=non-halal");
    await waitForCatalog(page);

    await expect(page.getByRole("combobox", { name: "논할랄 상품 표시" })).toHaveValue("only");
    const cards = page.locator(".product-card");
    await expect.poll(() => cards.count(), { message: "논할랄 카테고리 상품" }).toBeGreaterThan(0);
    await expect(page.locator(".non-halal-badge")).toHaveCount(await cards.count());

    watch.assertClean("논할랄 가상 카테고리");
  });

  test("모바일 헤더는 홈과 구매 목록만 간결하게 유지한다", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    const watch = watchForFailures(page);
    await page.goto("/category?c=noodles");

    await expect(page.locator(".brand")).toBeVisible();
    await expect(page.locator(".list-link")).toBeVisible();
    await expect(page.locator(".menu-button, .mobile-nav")).toHaveCount(0);

    watch.assertClean("간결한 모바일 헤더");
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
    await waitForCatalog(page);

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

  test("상품 카드의 조용한 신고 링크가 같은 화면에서 신고 창을 연다", async ({ page }) => {
    // 외부 Turnstile 상태에 기대지 않고, 우리 화면의 연결만 검증합니다.
    await page.route("https://challenges.cloudflare.com/**", (route) => route.fulfill({
      contentType: "application/javascript",
      body: "window.turnstile={render:()=>\"e2e-widget\",reset:()=>{}};",
    }));
    const watch = watchForFailures(page);
    await page.goto("/category?c=noodles");
    await waitForCatalog(page);

    const firstCard = page.locator(".product-card").first();
    await firstCard.getByRole("button", { name: "정보가 잘못됐나요?" }).click();
    const dialog = page.getByRole("dialog", { name: "어떤 정보가 잘못됐나요?" });
    await expect(dialog).toBeVisible();
    // 실제로 고칠 수 있는 것만 내놓는다. 가격·품절·상품명은 매장 원본 값이라
    // 신고를 받아도 우리가 고칠 것이 없어 뺐다.
    for (const reason of ["카테고리", "할랄 표시", "사진", "기타"]) {
      await expect(dialog.getByText(reason, { exact: true })).toBeVisible();
    }
    for (const removed of ["가격", "품절 여부", "상품명"]) {
      await expect(dialog.getByText(removed, { exact: true })).toHaveCount(0);
    }
    await dialog.getByRole("button", { name: "신고 창 닫기" }).click();
    await expect(dialog).toHaveCount(0);
    watch.assertClean("상품 카드 신고 창");
  });
});
