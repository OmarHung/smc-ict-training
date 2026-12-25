import type { Candle } from "@/types/market";

const MS_PER_SECOND = 1000;

/** 圖表使用的一根 K 線。時間換算成 UTC epoch 秒，資料載入與繪圖共用同一種座標。 */
export interface CandleBar {
  /** 開盤時間（UTC epoch 秒）。同一個資料集裡不會重複。 */
  time: number;
  /** 收盤時間（UTC epoch 秒）。 */
  closeTime: number;
  open: number;
  high: number;
  low: number;
  close: number;
  /** Base asset 的數量。 */
  volume: number;
  /** 尚未收盤的 K 線數值還會變動，後續的分析一律不使用。 */
  isClosed: boolean;
}

function toEpochSeconds(isoTime: string): number {
  return Math.floor(Date.parse(isoTime) / MS_PER_SECOND);
}

export function toCandleBar(candle: Candle): CandleBar {
  return {
    time: toEpochSeconds(candle.open_time),
    closeTime: toEpochSeconds(candle.close_time),
    open: candle.open,
    high: candle.high,
    low: candle.low,
    close: candle.close,
    volume: candle.volume,
    isClosed: candle.is_closed,
  };
}

/**
 * 把分頁載入的 K 線合併成一條由舊到新、開盤時間不重複的序列（圖表要求嚴格遞增）。
 * `pages[0]` 是最新的一頁，後面的頁面越來越舊；同一根 K 線出現在兩頁時以較新的一頁為準。
 */
export function mergeCandlePages(pages: readonly (readonly Candle[])[]): CandleBar[] {
  const barsByTime = new Map<number, CandleBar>();
  for (const page of [...pages].reverse()) {
    for (const candle of page) {
      const bar = toCandleBar(candle);
      barsByTime.set(bar.time, bar);
    }
  }
  return [...barsByTime.values()].sort((a, b) => a.time - b.time);
}

/**
 * 往前載入下一頁要用的 `end`（開盤時間的上界，不含）：目前最舊一頁裡最舊那根的開盤時間。
 * 後端回傳的不到一整頁，代表更早已經沒有資料，回傳 undefined。
 */
export function getEarlierCursor(
  oldestPage: readonly Candle[],
  pageSize: number,
): string | undefined {
  return oldestPage.length < pageSize ? undefined : oldestPage[0]?.open_time;
}
