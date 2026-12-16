export type ProductBase = {
  rid: string;
  s: string;
  n: string;
  cp?: number;
  a: "in_stock" | "out_of_stock" | "unknown" | string;
  promo?: string;
  exp?: string;
  c?: string[];
  /** 매장 명시 또는 상품명에 돼지고기가 명확한 상품에만 있다. */
  h?: "non_halal";
  u: string;
  /** 미러링된 상품 이미지 경로. 사진이 없는 상품에는 없다. */
  im?: string;
  /**
   * 매장이 다른 언어로도 제공하는 이름. `n` 과 실제로 다를 때만 있다.
   * 표시와 검색에만 쓴다. 분류·가격·재고는 계속 매장 원본을 따른다.
   */
  ln?: Record<string, string>;
};

export type Product = ProductBase & (
  | { ps: "valid"; p: number }
  | { ps: "explicit_free_promotion" | "missing"; p: null }
);

export type Shop = {
  name: string;
  t: string;
  st: string;
  count: number;
  currency?: string;
};

export type Shops = Record<string, Shop>;

export const LIST_STORAGE_KEY = "korea-in-uae-shopping-list";
export const LIST_EVENT = "korea-in-uae-list-updated";
export const LIST_SCHEMA_VERSION = 2;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

const isPositiveNumber = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value) && value > 0;

/** 문자열 값만 남긴다. 저장된 목록에 뭐가 들어 있을지 모른다. */
function localizedNames(value: unknown): Record<string, string> | null {
  if (!isRecord(value)) return null;
  const out: Record<string, string> = {};
  for (const [locale, name] of Object.entries(value)) {
    if (typeof name === "string" && name.length > 0) out[locale] = name;
  }
  return Object.keys(out).length ? out : null;
}

/**
 * 화면에 보여줄 이름.
 *
 * **이름을 읽는 모든 자리가 이 함수를 쓴다.** 카드만 고치면 구매 목록과
 * 신고 창에서 다시 영어로 보인다. 접근성 문구(alt·aria-label)도 같다.
 */
export function displayProductName(product: Pick<Product, "n" | "ln">, locale = "ko") {
  return product.ln?.[locale] || product.n;
}

export function normalizeStoredProduct(value: unknown): Product | null {
  if (!isRecord(value)) return null;
  const { rid, s, n, u } = value;
  if (![rid, s, n, u].every((field) => typeof field === "string" && field.length > 0)) return null;

  const promo = typeof value.promo === "string" ? value.promo : undefined;
  const rawStatus = value.ps;
  let price: Product["p"];
  let priceStatus: Product["ps"];

  if (rawStatus === "valid") {
    if (!isPositiveNumber(value.p)) return null;
    price = value.p;
    priceStatus = "valid";
  } else if (rawStatus === "explicit_free_promotion" || rawStatus === "missing") {
    if (value.p !== null && value.p !== undefined && value.p !== 0) return null;
    price = null;
    priceStatus = rawStatus;
  } else if (rawStatus === undefined) {
    if (isPositiveNumber(value.p)) {
      price = value.p;
      priceStatus = "valid";
    } else {
      price = null;
      priceStatus = promo?.toLocaleLowerCase().includes("free")
        ? "explicit_free_promotion"
        : "missing";
    }
  } else {
    return null;
  }

  const localized = localizedNames(value.ln);
  const productBase: ProductBase = {
    rid: rid as string,
    s: s as string,
    n: n as string,
    u: u as string,
    a: typeof value.a === "string" ? value.a : "unknown",
    ...(isPositiveNumber(value.cp) ? { cp: value.cp } : {}),
    ...(promo ? { promo } : {}),
    ...(typeof value.exp === "string" ? { exp: value.exp } : {}),
    ...(Array.isArray(value.c) ? { c: value.c.filter((item): item is string => typeof item === "string") } : {}),
    ...(value.h === "non_halal" ? { h: value.h } : {}),
    ...(localized ? { ln: localized } : {}),
  };

  return priceStatus === "valid"
    ? { ...productBase, ps: priceStatus, p: price as number }
    : { ...productBase, ps: priceStatus, p: null };
}

export function readStoredList(): Product[] {
  if (typeof window === "undefined") return [];
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(LIST_STORAGE_KEY) || "[]");
    const rawItems = Array.isArray(parsed)
      ? parsed
      : isRecord(parsed) && Array.isArray(parsed.items)
        ? parsed.items
        : [];
    const seen = new Set<string>();
    return rawItems.flatMap((item) => {
      const product = normalizeStoredProduct(item);
      if (!product || seen.has(product.rid)) return [];
      seen.add(product.rid);
      return [product];
    });
  } catch {
    return [];
  }
}

export function writeStoredList(items: Product[]) {
  localStorage.setItem(
    LIST_STORAGE_KEY,
    JSON.stringify({ version: LIST_SCHEMA_VERSION, items }),
  );
}

export type SortMode = "relevance" | "low" | "high";

/**
 * 표시 순서. **품절은 어떤 정렬에서도 재고 상품 뒤다.**
 *
 * 예전에는 검색기가 품절에 `-500` 을 주고 점수가 남은 것만 돌려줬다. 감점이
 * 이름으로 얻을 수 있는 최대 점수보다 커서 사실상 제외였고, 화면의
 * `품절 제외` 토글을 꺼도 상품이 돌아오지 않았다. 이제 검색 일치와 재고
 * 순서를 나눠, 일치 여부는 검색기가 정하고 순서는 여기서 정한다.
 *
 * React 를 끌어오지 않는 곳에 둔다. 브라우저 없이 이 계약만 시험할 수 있어야 한다.
 */
export function compareForDisplay(sort: SortMode) {
  const priceGroup = (product: Product) => product.ps === "valid" ? 0 : product.ps === "explicit_free_promotion" ? 1 : 2;
  // `unknown` 은 품절이 아니다. 필터 계약과 같게 `out_of_stock` 만 뒤로 보낸다.
  const stockGroup = (product: Product) => product.a === "out_of_stock" ? 1 : 0;

  return (a: Product, b: Product) => {
    const stockDifference = stockGroup(a) - stockGroup(b);
    if (stockDifference !== 0) return stockDifference;
    // 관련도순은 들어온 순서가 이미 관련도순이다. 0 을 돌려 그대로 둔다
    // (정렬이 안정적이라 재고 그룹만 갈린다).
    if (sort === "relevance") return 0;
    const groupDifference = priceGroup(a) - priceGroup(b);
    if (groupDifference !== 0) return groupDifference;
    if (a.ps === "valid" && b.ps === "valid") {
      const priceDifference = sort === "low" ? a.p - b.p : b.p - a.p;
      if (priceDifference !== 0) return priceDifference;
    }
    return a.rid.localeCompare(b.rid);
  };
}

export function productPriceLabel(product: Product) {
  if (product.ps === "valid") return `AED ${product.p.toFixed(2)}`;
  if (product.ps === "explicit_free_promotion") return "매장 표기 AED 0";
  return "가격은 매장에서 확인";
}

// 매장 수집 시각. 홈과 데이터 안내가 같은 문구로 보여준다.
export const formatCheckedAt = (value: string) =>
  new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Dubai",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit"
  }).format(new Date(value));

/**
 * 원래 매장 장바구니에 바로 담는 링크를 줄 수 있는 매장.
 *
 * Shopify 매장만 공식 기능으로 이게 된다. `/cart/add?id[]=변형번호` 는 Shopify 가
 * 모든 상점에 열어 둔 주소이고, 누르면 그 매장 사이트에서 방문자 본인의
 * 장바구니에 상품이 들어간 뒤 장바구니 화면이 열린다. 결제 직전에 멈추며
 * 우리는 매장 장바구니를 읽거나 바꾸지 않는다.
 *
 * Cafe24(DKJ·원마트·하나름)와 Odoo(신선미)는 장바구니 담기가 매장 페이지 안의
 * 스크립트 요청(POST, Odoo 는 보안 토큰 포함)이라 다른 사이트에서 공식적으로
 * 걸 수 있는 링크가 없다. 매장이 앱·모듈을 설치해 주기 전까지는 상품 페이지
 * 열기만 지원한다. 자세한 사정은 docs/purchase-handoff.md 에 있다.
 */
export const CART_LINK_SHOPS: Record<string, string> = {
  "1004": "https://1004gourmet.com",
  asaks: "https://asaksuae.com",
};

/** 상품 주소에서 Shopify 변형 번호를 꺼낸다. 매장 주소가 아니면 쓰지 않는다. */
export function shopifyVariantId(product: Pick<Product, "s" | "u">): string | null {
  const origin = CART_LINK_SHOPS[product.s];
  if (!origin) return null;
  let url: URL;
  try {
    url = new URL(product.u);
  } catch {
    return null;
  }
  const expectedHost = new URL(origin).hostname;
  const host = url.hostname.replace(/^www\./, "");
  if (url.protocol !== "https:" || host !== expectedHost || !url.pathname.startsWith("/products/")) return null;
  const variant = url.searchParams.get("variant");
  return variant && /^\d{1,20}$/.test(variant) ? variant : null;
}

/**
 * 여러 상품을 한 번에 원래 매장 장바구니에 담는 주소. 담을 수 없는 상품
 * (다른 매장, 품절, 변형 번호 없음)은 빼고, 하나도 없으면 null 이다.
 */
export function cartAddUrl(products: Array<Pick<Product, "s" | "u" | "a">>): string | null {
  const shopId = products[0]?.s;
  if (!shopId || !CART_LINK_SHOPS[shopId]) return null;
  const variants = products
    .filter((product) => product.s === shopId && product.a !== "out_of_stock")
    .map(shopifyVariantId)
    .filter((variant): variant is string => variant !== null);
  const unique = [...new Set(variants)];
  if (unique.length === 0) return null;
  const query = unique.map((variant) => `id[]=${variant}`).join("&");
  return `${CART_LINK_SHOPS[shopId]}/cart/add?${query}`;
}
