import { expect, test } from "@playwright/test";

import { IMAGE_HOST, watchForFailures } from "./support";

/**
 * 이미지 상태 점검 — **비차단**입니다.
 *
 * 여기서 실패해도 가격 데이터 push·사이트 배포·롤백을 막지 않습니다. 대신
 * GitHub warning 과 Playwright 리포트로 반드시 드러냅니다. 조용히 묻히면
 * 사진이 전부 깨진 채로 며칠이 갑니다.
 *
 * 차단형(`npm run test:e2e`)은 `--grep-invert @image-health` 로 이 파일을
 * 건너뜁니다. 실행은 `npm run test:image-health` 입니다.
 *
 * 로컬 빌드가 아니라 배포된 사이트를 대상으로 도는 편이 낫습니다.
 * 실제 사용자가 지나는 경로와 같아야 의미가 있습니다.
 *
 *   E2E_BASE_URL=https://test.korea-in-uae.com npm run test:image-health
 */
test.describe("이미지 상태 점검", () => {
  test("@image-health Hanarum Mart 사진이 R2에서 실제로 로드된다", async ({ page }) => {
    const watch = watchForFailures(page);
    await page.goto("/search?q=%EC%98%A4%EB%9A%9C%EA%B8%B0");
    await page.locator(".catalog-toolbar select").first().selectOption("hmart");

    // 필터가 실제로 반영된 뒤에 단언합니다. 곧바로 보면 이전 목록을 읽어
    // 간헐적으로 실패합니다. 비차단 테스트라도 flaky 하면 경고가 무시됩니다.
    const card = page.locator(".product-card").first();
    await expect(card).toContainText("Hanarum Mart");

    const image = card.locator("img").first();
    await expect(image).toHaveAttribute(
      "src",
      new RegExp(`^https://${IMAGE_HOST.replace(/\./g, "\\.")}/images/hmart/[a-f0-9]{64}\\.webp$`)
    );

    // 화면 밖에 있으면 lazy loading 때문에 요청 자체가 없습니다. 과거 리뷰가
    // 이것을 "로드 실패" 로 오인한 적이 있습니다.
    await image.scrollIntoViewIfNeeded();

    await expect
      .poll(
        () =>
          image.evaluate(
            (element: HTMLImageElement) => element.complete && element.naturalWidth > 0
          ),
        { message: "Hanarum Mart 이미지가 R2에서 로드되어야 함" }
      )
      .toBe(true);

    expect(watch.imageFailures, "이미지 요청 실패").toEqual([]);
  });
});
