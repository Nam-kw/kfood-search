export type Product = {
  rid: string;
  s: string;
  n: string;
  p: number;
  cp?: number;
  a: "in_stock" | "out_of_stock" | "unknown" | string;
  promo?: string;
  exp?: string;
  c?: string[];
  u: string;
};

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
