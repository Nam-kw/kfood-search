export type ProductBase = {
  rid: string;
  s: string;
  n: string;
  cp?: number;
  a: "in_stock" | "out_of_stock" | "unknown" | string;
  promo?: string;
  exp?: string;
  c?: string[];
  u: string;
  /** 미러링된 상품 이미지 경로. 사진이 없는 상품에는 없다. */
  im?: string;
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

export const categoryNames: Record<string, string> = {
  noodles: "라면·면",
  seaweed: "김·해조류",
  frozen: "냉동식품",
  sauces: "소스·양념",
  snacks: "과자·간식",
  "kimchi-sides": "김치·반찬",
  drinks: "음료·차",
  "rice-grains": "쌀·곡물",
  chilled: "냉장·신선",
  "ready-meals": "간편식·통조림",
  "meat-seafood": "육류·수산",
  household: "생활용품",
  other: "기타"
};

export const LIST_STORAGE_KEY = "korea-in-uae-shopping-list";
export const LIST_EVENT = "korea-in-uae-list-updated";
export const LIST_SCHEMA_VERSION = 2;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

const isPositiveNumber = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value) && value > 0;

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
