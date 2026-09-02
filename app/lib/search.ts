import type { Product } from "./catalog";

export type AliasGroup = { syn: string[]; weak?: string[]; categories?: string[] };

export const normalize = (value: string) =>
  value.normalize("NFKC").toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/**
 * 띄어쓰기를 지운 비교용 형태.
 *
 * 매장마다 같은 상품을 `초코 하임` 과 `화이트하임` 으로 다르게 적는다.
 * 사용자가 어느 쪽으로 치든 찾아야 한다. 정규화 결과에만 적용하므로
 * 원본 상품명은 그대로 보여준다.
 */
const squash = (value: string) => value.replace(/ /gu, "");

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
  const squashed = squash(normalized);
  const alias = aliases.find((group) => group.syn.some((term) => squash(normalize(term)) === squashed));
  const synonyms = alias?.syn.map(normalize) || [];

  /** 이름 하나에 대한 점수. 상품 단위 가산점·감점은 여기 넣지 않는다. */
  const nameScore = (value: string) => {
    const name = normalize(value);
    let score = 0;
    if (name === normalized) score += 160;
    if (name.includes(normalized)) score += 100;
    if (tokens.every((token) => name.includes(token))) score += 70;
    // 띄어쓰기만 다른 경우. 위 두 줄에 걸린 상품에도 똑같이 더해지므로
    // 서로의 순위를 흔들지 않는다.
    if (squash(name).includes(squashed)) score += 60;
    if (synonyms.some((term) => name.includes(term))) score += 55;
    return score;
  };

  return items
    .map((product) => {
      // 한 상품이 이름을 여러 개 가질 수 있다(기준 이름 + 현지화 이름).
      // **합산하지 않는다.** 합치면 두 이름에 다 걸린 상품이 부당하게 위로 간다.
      let score = nameScore(product.n);
      for (const localized of Object.values(product.ln || {})) {
        const alt = nameScore(localized);
        if (alt > score) score = alt;
      }
      // 카테고리 가산점은 순위를 다듬는 용도다. 이것만으로 검색 결과가 되면
      // `신라면` 이 재고 있는 면류 192개를 전부 데려온다. 이미 무언가에
      // 걸린 상품에만, 상품당 한 번만 더한다.
      if (score > 0 && alias?.categories?.some((category) => product.c?.includes(category))) score += 12;
      // 재고 상태는 여기서 보지 않는다. 예전에는 품절에 -500 을 주고 `score > 0`
      // 만 남겼는데, 감점이 이름 최대 점수보다 커서 사실상 제외였다. 화면의
      // `품절 제외` 토글을 꺼도 검색기가 이미 버려서 되돌릴 수 없었다.
      // 품절을 뒤로 보내는 것은 표시 단계(compareForDisplay)의 일이다.
      return { product, score };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.product.rid.localeCompare(b.product.rid))
    .map((entry) => entry.product);
}
