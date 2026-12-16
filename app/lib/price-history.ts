// 상품별 가격 변화 기록. 파일은 scraper/price_history.py 가 매일 만든다.
// 상품 ID 를 FNV-1a 32비트로 해시해 32개 파일 중 하나를 고른다. 파이썬 쪽과
// 계산이 같아야 하므로 바꿀 때는 두 곳을 함께 바꾼다.

export const PRICE_HISTORY_SHARDS = 32;

/** [UAE 날짜, 가격, 정상가(할인일 때만)] */
export type PricePoint = [string, number] | [string, number, number];

export function fnv1a32(text: string): number {
  let value = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(text)) {
    value ^= byte;
    value = Math.imul(value, 0x01000193) >>> 0;
  }
  return value >>> 0;
}

export function priceHistoryShard(rid: string): string {
  return String(fnv1a32(rid) % PRICE_HISTORY_SHARDS).padStart(2, "0");
}

const shardCache = new Map<string, Promise<Record<string, PricePoint[]>>>();

export function loadPriceHistory(rid: string): Promise<PricePoint[] | null> {
  const shard = priceHistoryShard(rid);
  let pending = shardCache.get(shard);
  if (!pending) {
    pending = fetch(`/data/price-history/${shard}.json`)
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      })
      .then((payload: { items?: Record<string, PricePoint[]> }) => payload.items ?? {});
    // 실패한 요청은 캐시에 남기지 않아 다음에 다시 시도할 수 있게 한다.
    pending.catch(() => shardCache.delete(shard));
    shardCache.set(shard, pending);
  }
  return pending.then((items) => {
    const points = items[rid];
    return Array.isArray(points) && points.length > 0 ? points : null;
  });
}

export function daysBetween(from: string, to: string): number {
  const start = Date.parse(`${from}T00:00:00Z`);
  const end = Date.parse(`${to}T00:00:00Z`);
  return Math.max(0, Math.round((end - start) / 86_400_000));
}

function koreanDate(date: string): string {
  const [, month, day] = date.split("-").map(Number);
  return `${month}월 ${day}일`;
}

export type PriceSummary = {
  low: number;
  high: number;
  current: number;
  lowDate: string;
  sinceDate: string;
  sentence: string;
};

/** 화면에 한 줄로 보여줄 요약. 지금이 싼 때인지가 핵심이다. */
export function summarizePriceHistory(points: PricePoint[], today: string): PriceSummary {
  const prices = points.map((point) => point[1]);
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  const current = prices[prices.length - 1];
  const sinceDate = points[0][0];
  // 가장 최근에 최저가였던 날을 보여준다.
  let lowDate = sinceDate;
  for (const point of points) if (point[1] === low) lowDate = point[0];
  const span = daysBetween(sinceDate, today);
  const period = span >= 1 ? `${koreanDate(sinceDate)}부터 ${span}일 동안` : "기록을 시작한 뒤로";

  let sentence: string;
  if (low === high) {
    sentence = `${period} 가격이 AED ${current.toFixed(2)}에서 바뀐 적이 없어요.`;
  } else if (current <= low) {
    sentence = `지금이 ${period} 가장 싼 가격이에요. 가장 비쌀 때는 AED ${high.toFixed(2)}까지 올랐어요.`;
  } else {
    const percent = Math.round(((current - low) / low) * 100);
    sentence = `${period} 가장 쌌던 때는 ${koreanDate(lowDate)}로 AED ${low.toFixed(2)}까지 내려갔어요. 지금은 그보다 ${percent}% 비싸요.`;
  }
  return { low, high, current, lowDate, sinceDate, sentence };
}

export function uaeToday(now: Date = new Date()): string {
  // UAE 는 서머타임 없이 UTC+4 이다.
  return new Date(now.getTime() + 4 * 3_600_000).toISOString().slice(0, 10);
}
