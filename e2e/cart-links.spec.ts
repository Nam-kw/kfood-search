import { expect, test } from "@playwright/test";
import { watchForFailures } from "./support";

/**
 * 원래 매장 장바구니로 넘기는 링크.
 *
 * 저장된 구매 목록을 직접 넣어 매일 바뀌는 수집 데이터와 상관없이 본다.
 * Shopify 매장만 `/cart/add` 링크가 나오고, 나머지 매장은 상품을 하나씩 연다.
 */
const seeded = {
  version: 2,
  items: [
    { rid: "1004:1:111", s: "1004", n: "A", p: 10, ps: "valid", a: "in_stock", u: "https://1004gourmet.com/products/a?variant=111" },
    { rid: "1004:2:222", s: "1004", n: "B", p: 12, ps: "valid", a: "in_stock", u: "https://1004gourmet.com/products/b?variant=222" },
    { rid: "1004:3:333", s: "1004", n: "C", p: 14, ps: "valid", a: "out_of_stock", u: "https://1004gourmet.com/products/c?variant=333" },
    { rid: "dkj:9:_", s: "dkj", n: "D", p: 9, ps: "valid", a: "in_stock", u: "https://dkjfooduae.ae/product/d/9/" },
  ],
};

test("Shopify 매장은 장바구니에 한 번에 담는 링크, 나머지는 하나씩 열기", async ({ page }) => {
  const watch = watchForFailures(page);
  await page.addInitScript((value) => {
    localStorage.setItem("korea-in-uae-shopping-list", value);
  }, JSON.stringify(seeded));
  await page.goto("/list");
  await expect(page.locator(".list-item")).toHaveCount(4);

  const cartLinks = page.locator(".shop-cart-link");
  await expect(cartLinks).toHaveCount(1);
  // 품절 상품(333)은 빠진다.
  await expect(cartLinks.first()).toHaveAttribute(
    "href",
    "https://1004gourmet.com/cart/add?id[]=111&id[]=222",
  );
  await expect(page.getByText("품절 상품 1개는 빼고 담아요.")).toBeVisible();
  await expect(page.locator(".shop-action button")).toHaveCount(1);
  await expect(page.locator(".shop-action button")).toHaveText(/첫 상품 열기/);
  watch.assertClean("구매 목록 장바구니 링크");
});
