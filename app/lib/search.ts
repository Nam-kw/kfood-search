import type { Product } from "./catalog";

export type AliasGroup = { syn: string[]; weak?: string[]; categories?: string[] };

export const normalize = (value: string) =>
  value.normalize("NFKC").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/**
 * 검색 채점. 서버에서 돌던 것을 그대로 옮겼다.
 *
 * 옮긴 이유는 성능이 아니라 **CPU 한도**다. 이 함수가 쓰는 전체 인덱스를
 * 서버 번들에 정적 import 하면, 어느 경로로 들어와도 모듈 초기화에서 1.3 MB
 * 짜리 JS 객체를 만들며 무료 Worker 의 요청당 10ms 를 넘긴다. 홈과 /privacy
 * 까지 503 이 났다.
 */
export function scoreProducts(items: Product[], aliases: AliasGroup[], query: string): Product[] {
  const normalized = normalize(query);
  if (!normalized) return [];
  const tokens = normalized.split(" ").filter(Boolean);
  const alias = aliases.find((group) => group.syn.some((term) => normalize(term) === normalized));
  const synonyms = alias?.syn.map(normalize) || [];

  return items
    .map((product) => {
      const name = normalize(product.n);
      let score = 0;
      if (name === normalized) score += 160;
      if (name.includes(normalized)) score += 100;
      if (tokens.every((token) => name.includes(token))) score += 70;
      if (synonyms.some((term) => name.includes(term))) score += 55;
      if (alias?.categories?.some((category) => product.c?.includes(category))) score += 12;
      if (product.a === "out_of_stock") score -= 500;
      return { product, score };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.product.rid.localeCompare(b.product.rid))
    .map((entry) => entry.product);
}
