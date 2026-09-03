import { expect, test } from "@playwright/test";
import { scoreProducts, type AliasGroup } from "../app/lib/search";
import { compareForDisplay, type Product } from "../app/lib/catalog";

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
  // 실제 설정처럼 구·신 카테고리 ID 를 함께 적는다. 베타를 끄는 것이 공식
  // 복구 경로라 두 체계 모두에서 가산점이 붙어야 한다.
  { syn: ["간장", "soy sauce"], categories: ["sauces", "sauces-seasonings"] },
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

/**
 * 재고 상태는 **검색 일치 여부를 바꾸지 않는다.**
 *
 * 예전에는 품절에 `-500` 을 주고 점수가 남은 것만 돌려줬다. 감점이 이름으로
 * 얻을 수 있는 최대 점수보다 커서 사실상 제외였고, 화면의 `품절 제외` 토글을
 * 꺼도 상품이 돌아오지 않았다. 지금은 검색기가 일치만 정하고, 순서는
 * `compareForDisplay` 가 정한다.
 */
test("품절 상품도 이름이 맞으면 검색에 남는다", () => {
  const soldOut = product("a:1:_", "ramyun", { a: "out_of_stock" });

  expect(rids(scoreProducts([soldOut], ALIASES, "ramyun"))).toEqual(["a:1:_"]);
});

test("검색어와 무관하면 품절이든 아니든 들어오지 않는다", () => {
  const items = [
    product("a:1:_", "고추장 500g", { a: "out_of_stock" }),
    product("a:2:_", "고추장 1kg"),
  ];

  expect(scoreProducts(items, ALIASES, "ramyun")).toEqual([]);
});

test("현지화 이름으로 일치한 품절 상품도 남는다", () => {
  const items = [
    product("a:1:_", "Shin Ramyun 120g", { a: "out_of_stock", ln: { ko: "신라면 120g" } }),
  ];

  expect(rids(scoreProducts(items, ALIASES, "신라면"))).toEqual(["a:1:_"]);
});

test("품절은 어떤 정렬에서도 재고 상품 뒤다", () => {
  // 품절 쪽이 이름이 더 정확히 맞고 값도 가장 싸다. 그래도 뒤여야 한다.
  const soldOut = product("a:1:_", "ramyun", { a: "out_of_stock", p: 1 });
  const inStock = product("b:1:_", "Shin Ramyun 120g", { p: 9 });
  const unknown = product("c:1:_", "Cup Ramyun", { a: "unknown", p: 5 });

  for (const sort of ["relevance", "low", "high"] as const) {
    const ordered = [soldOut, inStock, unknown].sort(compareForDisplay(sort));
    expect(ordered[ordered.length - 1].rid, sort).toBe("a:1:_");
    // `unknown` 은 품절이 아니다. 필터 계약과 같다.
    expect(rids(ordered).indexOf("c:1:_"), sort).toBeLessThan(2);
  }
});

test("같은 재고 그룹 안에서는 기존 정렬 계약이 그대로다", () => {
  const cheap = product("b:2:_", "ramyun", { p: 3 });
  const dear = product("a:1:_", "ramyun", { p: 8 });
  const free = product("a:2:_", "ramyun", { ps: "explicit_free_promotion", p: null } as Partial<Product>);

  expect(rids([dear, cheap, free].sort(compareForDisplay("low")))).toEqual(["b:2:_", "a:1:_", "a:2:_"]);
  expect(rids([cheap, dear, free].sort(compareForDisplay("high")))).toEqual(["a:1:_", "b:2:_", "a:2:_"]);

  // 관련도순은 들어온 순서를 지킨다. 검색기가 정한 순위를 뒤집지 않는다.
  expect(rids([dear, cheap].sort(compareForDisplay("relevance")))).toEqual(["a:1:_", "b:2:_"]);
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

test("구·신 카테고리 체계 어느 쪽에서도 가산점이 정확히 한 번 붙는다", () => {
  // 별칭에 두 체계의 ID 를 함께 적는다. 상품은 모드에 따라 한쪽 ID 만 갖는데,
  // 전환 중이거나 override 가 겹치면 둘 다 가질 수도 있다. 어느 경우든 가산점은
  // 한 번이어야 한다. 두 번 붙으면 그 상품만 부당하게 올라간다.
  const [neither, oldId, newId, both] = [
    product("a:1:_", "간장 종지", { c: ["household"] }),
    product("a:2:_", "진간장 500ml", { c: ["sauces"] }),
    product("a:3:_", "국간장 500ml", { c: ["sauces-seasonings"] }),
    product("a:4:_", "양조간장 500ml", { c: ["sauces", "sauces-seasonings"] }),
  ];

  // 셋 다 가산점을 받아 종지보다 앞선다. 이름 점수가 같으므로 rid 로 갈린다.
  // `both` 가 두 번 받았다면 rid 가 가장 뒤인데도 맨 앞으로 올라온다.
  const found = rids(scoreProducts([neither, oldId, newId, both], ALIASES, "간장"));
  expect(found).toEqual(["a:2:_", "a:3:_", "a:4:_", "a:1:_"]);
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
