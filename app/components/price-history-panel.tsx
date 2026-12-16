"use client";

import { useEffect, useState } from "react";
import {
  daysBetween,
  loadPriceHistory,
  summarizePriceHistory,
  uaeToday,
  type PricePoint,
} from "@/app/lib/price-history";

type State =
  | { status: "loading" }
  | { status: "error" }
  | { status: "empty" }
  | { status: "ready"; points: PricePoint[] };

const WIDTH = 280;
const HEIGHT = 96;
const PAD_X = 4;
const PAD_TOP = 10;
const PAD_BOTTOM = 10;

function chartPath(points: PricePoint[], today: string, low: number, high: number) {
  const start = points[0][0];
  const total = Math.max(1, daysBetween(start, today));
  const spread = high - low || 1;
  const x = (date: string) => PAD_X + (daysBetween(start, date) / total) * (WIDTH - PAD_X * 2);
  const y = (price: number) =>
    high === low
      ? HEIGHT / 2
      : PAD_TOP + ((high - price) / spread) * (HEIGHT - PAD_TOP - PAD_BOTTOM);

  // 가격은 바뀐 날까지 그대로였으므로 계단 모양으로 잇는다.
  let d = `M ${x(points[0][0]).toFixed(1)} ${y(points[0][1]).toFixed(1)}`;
  const dots: { cx: number; cy: number; sale: boolean; key: string }[] = [];
  points.forEach((point, index) => {
    const px = x(point[0]);
    const py = y(point[1]);
    if (index > 0) d += ` H ${px.toFixed(1)} V ${py.toFixed(1)}`;
    dots.push({ cx: px, cy: py, sale: point.length === 3, key: `${point[0]}-${index}` });
  });
  d += ` H ${x(today).toFixed(1)}`;
  return { d, dots };
}

export function PriceHistoryPanel({ rid }: { rid: string }) {
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    loadPriceHistory(rid)
      .then((points) => {
        if (!cancelled) setState(points ? { status: "ready", points } : { status: "empty" });
      })
      .catch(() => {
        if (!cancelled) setState({ status: "error" });
      });
    return () => {
      cancelled = true;
    };
  }, [rid]);

  if (state.status === "loading") return <p className="price-history" aria-live="polite">가격 기록을 불러오는 중이에요…</p>;
  if (state.status === "error") return <p className="price-history" aria-live="polite">가격 기록을 불러오지 못했어요. 잠시 후 다시 눌러 주세요.</p>;
  if (state.status === "empty") return <p className="price-history" aria-live="polite">아직 이 상품의 가격 기록이 없어요.</p>;

  const today = uaeToday();
  const summary = summarizePriceHistory(state.points, today);
  const { d, dots } = chartPath(state.points, today, summary.low, summary.high);

  return (
    <div className="price-history" aria-live="polite">
      <p className="price-history-sentence">{summary.sentence}</p>
      {summary.low !== summary.high && (
        <figure>
          <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`가격 변화 그래프. 최저 AED ${summary.low.toFixed(2)}, 최고 AED ${summary.high.toFixed(2)}`}>
            <path d={d} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
            {dots.map((dot) => (
              <circle key={dot.key} cx={dot.cx} cy={dot.cy} r="2.6" className={dot.sale ? "is-sale" : undefined} />
            ))}
          </svg>
          <figcaption>
            <span>{summary.sinceDate.slice(5).replace("-", "/")}</span>
            <span>최저 AED {summary.low.toFixed(2)} · 최고 AED {summary.high.toFixed(2)}</span>
            <span>오늘</span>
          </figcaption>
        </figure>
      )}
    </div>
  );
}
