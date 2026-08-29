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
    ...(localizedNames(value.ln) ? { ln: localizedNames(value.ln) as Record<string, string> } : {}),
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
