import { expect, test } from "@playwright/test";
import { scoreProducts, type AliasGroup } from "../app/lib/search";
import type { Product } from "../app/lib/catalog";

/**
 * 검색 채점 계약.
 *
 * 예전에는 `scraper/search.py` 라는 두 번째 구현이 있었고 계약도 거기에만
 * 있었다. 2026-08-21 CPU 사고로 채점이 브라우저(`app/lib/search.ts`)로
 * 옮겨간 뒤 파이썬 사본은 한 번도 따라오지 않았다. 서비스 쪽이 네 번
 * 바뀌는 동안 검사는 8월 18일 코드를 채점하고 있었다.
 *
 * **그래서 실제로 화면이 쓰는 함수를 직접 부른다.** 브라우저는 필요 없다.
 * 여기 적힌 것이 지금 서비스의 동작이며, 바꾸려면 이 파일이 먼저 빨간불이
 * 되어야 한다.
 */

const ALIASES: AliasGroup[] = [
  { syn: ["라면", "ramyun", "ramen"] },
  { syn: ["간장", "soy sauce"], categories: ["sauces-seasonings"] },
];

/** 채점에 쓰이는 필드만 채운다. 나머지는 이 함수가 보지 않는다. */
function product(rid: string, name: string, extra: Partial<Product> = {}): Product {
  return {
    rid,
    s: rid.split(":")[0],
    n: name,
    u: `https://example.test/${rid}`,
    a: "in_stock",
    ps: "valid",
    p: 5,
    ...extra,
  } as Product;
}

const rids = (items: Product[]) => items.map((item) => item.rid);

test("띄어쓰기가 달라도 같은 상품을 찾는다", () => {
  // 매장마다 `초코 하임` 과 `화이트하임` 으로 다르게 적는다. 사용자가 어느
  // 쪽으로 치든 나와야 한다.
  const items = [product("a:1:_", "초코 하임 142g")];

  for (const query of ["초코하임", "초코 하임", "초코  하임"]) {
    expect(rids(scoreProducts(items, ALIASES, query)), query).toEqual(["a:1:_"]);
  }
});

test("별칭은 양방향으로 찾는다", () => {
  const items = [
    product("a:1:_", "신라면 120g"),
    product("b:1:_", "Shin Ramyun 120g"),
  ];

  // 한국어로 쳐도 영어 이름이, 영어로 쳐도 한국어 이름이 나온다.
  expect(rids(scoreProducts(items, ALIASES, "라면"))).toContain("b:1:_");
  expect(rids(scoreProducts(items, ALIASES, "ramyun"))).toContain("a:1:_");
});

test("품절 상품은 검색 결과에서 빠진다", () => {
  const items = [
    product("a:1:_", "ramyun", { a: "out_of_stock" }),
    product("b:1:_", "ramyun"),
  ];

  // `score -= 500` 은 이름으로 얻을 수 있는 최대 점수(445 + 카테고리 12)보다
  // 크다. 뒤로 미는 감점이 아니라 사실상 제외다. 지금 동작을 그대로 적는다.
  // 바꾸려면 검색 개선으로 따로 다룬다.
  expect(rids(scoreProducts(items, ALIASES, "ramyun"))).toEqual(["b:1:_"]);
  expect(scoreProducts([items[0]], ALIASES, "ramyun")).toEqual([]);
});

test("카테고리 가산점은 이미 걸린 상품에만, 한 번만 붙는다", () => {
  // 가산점만으로 결과가 되면 `신라면` 이 재고 있는 면류 전부를 데려온다.
  // 실제로 그렇게 터진 적이 있다(2026-08-25).
  const items = [
    product("a:1:_", "간장 종지", { c: ["household-kitchen"] }),
    product("a:2:_", "진간장 500ml", { c: ["sauces-seasonings"] }),
    product("a:3:_", "국간장", { c: ["sauces-seasonings"] }),
    // 이름이 전혀 안 걸리는 같은 카테고리 상품. 가산점만으로는 못 들어온다.
    product("a:4:_", "고춧가루 500g", { c: ["sauces-seasonings"] }),
  ];

  const found = rids(scoreProducts(items, ALIASES, "간장"));
  expect(found).not.toContain("a:4:_");
  // 카테고리가 맞는 쪽이 위, 종지는 아래.
  expect(found[found.length - 1]).toBe("a:1:_");
});

test("이름이 여러 개면 합산하지 않고 가장 높은 점수를 쓴다", () => {
  // 합산하면 기준 이름과 한국어 이름에 **둘 다** 걸린 상품이 부당하게 위로 간다.
  //
  // 두 상품의 최고 점수가 같도록 맞춰 뒀다. 최고값이면 동점이라 rid 로 갈려
  // `a:1` 이 먼저 온다. 합산이면 이름 두 개인 `a:2` 가 두 배 점수로 앞질러
  // 순서가 뒤집힌다. 점수를 직접 읽지 않고 순서로 판별한다.
  const oneName = product("a:1:_", "Shin Ramyun");
  const twoNames = product("a:2:_", "Shin Ramyun", { ln: { ko: "신라면 ramyun" } });

  for (const order of [[oneName, twoNames], [twoNames, oneName]]) {
    expect(rids(scoreProducts(order, ALIASES, "ramyun"))).toEqual(["a:1:_", "a:2:_"]);
  }
});

test("한국어 이름으로도 기준 이름으로도 같은 상품이 나온다", () => {
  const items = [product("a:1:_", "Dried Anchovy Gairi 1.5KG", { ln: { ko: "건멸치(가이리) 1.5KG" } })];

  expect(rids(scoreProducts(items, ALIASES, "건멸치"))).toEqual(["a:1:_"]);
  expect(rids(scoreProducts(items, ALIASES, "anchovy"))).toEqual(["a:1:_"]);
});

test("점수가 같으면 rid 순서로 고정된다", () => {
  // 같은 질의에 매번 같은 순서가 나와야 한다. 입력 순서가 결과를 바꾸면 안 된다.
  const items = [product("b:2:_", "ramyun"), product("a:1:_", "ramyun")];

  expect(rids(scoreProducts(items, ALIASES, "ramyun"))).toEqual(["a:1:_", "b:2:_"]);
  expect(rids(scoreProducts([...items].reverse(), ALIASES, "ramyun"))).toEqual(["a:1:_", "b:2:_"]);
});

test("빈 질의는 아무것도 반환하지 않는다", () => {
  const items = [product("a:1:_", "ramyun")];

  for (const query of ["", "   ", "!!!"]) {
    expect(scoreProducts(items, ALIASES, query), query).toEqual([]);
  }
});
