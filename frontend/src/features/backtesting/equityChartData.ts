import type { UTCTimestamp } from "lightweight-charts";

import type { Fact } from "@/components/FactList";
import { formatCount, formatUtcMinute } from "@/lib/format";
import type { EquityPoint } from "@/types/backtest";

import { formatMoney, formatPercent } from "./backtestFormat";

/**
 * 把後端的權益曲線整理成圖表與文字摘要要用的樣子。
 * 這裡只整理順序與單位，不補點、不平滑：畫出來的每一個值都是後端回傳的。
 */

const MS_PER_SECOND = 1000;

/** 至少要有兩個點才畫得出一條線；只有一個點時畫出來會像一張正常但空白的圖。 */
export const MIN_CHART_POINTS = 2;

/** 圖表上的一個值：時間（UTC 秒）與數值。 */
export interface EquitySeriesPoint {
  time: UTCTimestamp;
  value: number;
}

/** 圖表的三條線，時間嚴格遞增、沒有重複。 */
export interface EquitySeriesData {
  /** 含未實現損益的權益（那一段最後的值）。 */
  equity: EquitySeriesPoint[];
  /** 那一段裡最低的權益。 */
  equityLow: EquitySeriesPoint[];
  /** 回撤，畫成負的百分比（-20.83 代表從先前高點跌掉 20.83%），所以掛在 0 的下方。 */
  drawdown: EquitySeriesPoint[];
}

/** 時間可以放上時間軸的點。 */
interface TimedPoint {
  time: UTCTimestamp;
  point: EquityPoint;
}

/** ISO 8601 時間換成圖表用的 UTC 秒；格式不對時是 null。 */
export function toChartTime(iso: string): UTCTimestamp | null {
  const milliseconds = Date.parse(iso);
  if (Number.isNaN(milliseconds)) {
    return null;
  }
  return Math.floor(milliseconds / MS_PER_SECOND) as UTCTimestamp;
}

/**
 * 同一個時間有兩個點時合成一個：餘額與權益用後面那一個（比較新的狀態），
 * 最低的權益取比較低的、回撤取比較深的——合併不可以把最糟的情況藏起來。
 */
function mergePeriods(earlier: EquityPoint, later: EquityPoint): EquityPoint {
  return {
    ...later,
    equity_low: Math.min(earlier.equity_low, later.equity_low),
    drawdown_pct: Math.max(earlier.drawdown_pct, later.drawdown_pct),
  };
}

/**
 * 依時間由舊到新排好、時間不重複的點。圖表函式庫遇到沒有排序或重複的時間會直接丟出錯誤，
 * 所以時間不合格式的點不畫，同一個時間的點合成一個。
 */
function orderPoints(points: readonly EquityPoint[]): TimedPoint[] {
  // flatMap 產生的是新的陣列，排序不會動到傳進來的點。
  const sorted = points
    .flatMap((point): TimedPoint[] => {
      const time = toChartTime(point.time);
      return time === null ? [] : [{ time, point }];
    })
    .sort((a, b) => a.time - b.time);

  return sorted.reduce<TimedPoint[]>((ordered, current) => {
    const previous = ordered.at(-1);
    if (previous === undefined || previous.time !== current.time) {
      return [...ordered, current];
    }
    const merged = { time: current.time, point: mergePeriods(previous.point, current.point) };
    return [...ordered.slice(0, -1), merged];
  }, []);
}

/** 回撤在圖上是負的百分比；沒有回撤時是 0（不是 -0）。 */
function toDrawdownValue(drawdownPct: number): number {
  return drawdownPct === 0 ? 0 : -drawdownPct;
}

/** 權益曲線的三條線。 */
export function toEquitySeriesData(points: readonly EquityPoint[]): EquitySeriesData {
  const ordered = orderPoints(points);

  return {
    equity: ordered.map(({ time, point }) => ({ time, value: point.equity })),
    equityLow: ordered.map(({ time, point }) => ({ time, value: point.equity_low })),
    drawdown: ordered.map(({ time, point }) => ({
      time,
      value: toDrawdownValue(point.drawdown_pct),
    })),
  };
}

/** 資料點夠不夠畫出一條線。 */
export function hasEnoughPoints(data: EquitySeriesData): boolean {
  return data.equity.length >= MIN_CHART_POINTS;
}

/** 權益曲線的文字摘要：不看圖也能知道曲線從哪裡到哪裡、最糟的時候在哪裡。 */
export interface EquitySummary {
  /** 第一個與最後一個點的時間（後端回傳的 ISO 8601 字串）。 */
  firstTime: string;
  lastTime: string;
  startEquity: number;
  endEquity: number;
  /** 所有點裡最低的權益（各段的 `equity_low`）。 */
  lowestEquity: number;
  /** 所有點裡最深的回撤（正數，%）。 */
  deepestDrawdownPct: number;
  pointCount: number;
}

/** 由曲線上的點算出摘要；沒有任何可以用的點時是 null。 */
export function summarizeEquity(points: readonly EquityPoint[]): EquitySummary | null {
  const ordered = orderPoints(points).map(({ point }) => point);
  const first = ordered.at(0);
  const last = ordered.at(-1);
  if (first === undefined || last === undefined) {
    return null;
  }
  return {
    firstTime: first.time,
    lastTime: last.time,
    startEquity: first.equity,
    endEquity: last.equity,
    lowestEquity: Math.min(...ordered.map((point) => point.equity_low)),
    deepestDrawdownPct: Math.max(...ordered.map((point) => point.drawdown_pct)),
    pointCount: ordered.length,
  };
}

/** 摘要在畫面上的樣子：名稱與格式化好的值。 */
export function listEquityFacts(summary: EquitySummary): Fact[] {
  return [
    { label: "期初權益", value: formatMoney(summary.startEquity) },
    { label: "期末權益", value: formatMoney(summary.endEquity) },
    { label: "最低權益", value: formatMoney(summary.lowestEquity) },
    { label: "最深回撤", value: formatPercent(summary.deepestDrawdownPct) },
    { label: "第一個時間點", value: formatUtcMinute(summary.firstTime) },
    { label: "最後一個時間點", value: formatUtcMinute(summary.lastTime) },
    { label: "資料點數", value: formatCount(summary.pointCount) },
  ];
}
