import type { CandleBar } from "../candleBars";

const MS_PER_SECOND = 1000;

/** ISO 8601 時間換成圖表使用的 UTC epoch 秒。 */
export function toEpochSeconds(isoTime: string): number {
  return Math.floor(Date.parse(isoTime) / MS_PER_SECOND);
}

/**
 * 把分析結果的時間對應到載入的 K 線。K 線的位置（index）就是圖表的 logical index。
 * 分析結果的 `candle_time` 是 K 線的開盤時間，其餘的 `*_at` 都是某一根 K 線的收盤時間。
 */
export interface BarLookup {
  /** 由舊到新的 K 線。 */
  bars: readonly CandleBar[];
  /** 開盤時間 → 位置。 */
  indexByOpen: ReadonlyMap<number, number>;
  /** 最後一根的位置；沒有 K 線時為 null。 */
  lastIndex: number | null;
}

export function createBarLookup(bars: readonly CandleBar[]): BarLookup {
  return {
    bars,
    indexByOpen: new Map(bars.map((bar, index) => [bar.time, index])),
    lastIndex: bars.length === 0 ? null : bars.length - 1,
  };
}

/** 在這個時間開盤的那一根；沒有載入（或那個時間不是開盤時間）回傳 null。 */
export function findBarAtOpen(lookup: BarLookup, isoTime: string): number | null {
  return lookup.indexByOpen.get(toEpochSeconds(isoTime)) ?? null;
}

/** 第一個符合條件的位置（條件對 K 線序列是單調的：前面都不符合、後面都符合）。 */
function findFirstIndex(bars: readonly CandleBar[], matches: (bar: CandleBar) => boolean): number {
  let low = 0;
  let high = bars.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (matches(bars[middle])) {
      high = middle;
    } else {
      low = middle + 1;
    }
  }
  return low;
}

/**
 * 一段期間在圖上的起點：開盤時間不早於 `isoTime` 的第一根。
 * 比載入範圍還早時從第一根開始；比最後一根還晚時回傳 null（畫不出來）。
 */
export function findStartIndex(lookup: BarLookup, isoTime: string): number | null {
  const time = toEpochSeconds(isoTime);
  const index = findFirstIndex(lookup.bars, (bar) => bar.time >= time);
  return index < lookup.bars.length ? index : null;
}

/**
 * 「到 `isoTime` 為止、不含那個時刻」的期間在圖上的最後一根：開盤時間早於 `isoTime` 的最後一根。
 * 沒有任何一根在那之前開盤時回傳 null（整段都在載入範圍之前）。
 */
export function findLastOpenBefore(lookup: BarLookup, isoTime: string): number | null {
  const time = toEpochSeconds(isoTime);
  const firstAtOrAfter = findFirstIndex(lookup.bars, (bar) => bar.time >= time);
  return firstAtOrAfter === 0 ? null : firstAtOrAfter - 1;
}

/**
 * 一段期間在圖上的終點：收盤時間不晚於 `isoTime` 的最後一根；`null` 表示還沒有結束，畫到最後一根。
 * 在第一根收盤之前就結束時回傳 null（整段都在載入範圍之前）。
 */
export function findEndIndex(lookup: BarLookup, isoTime: string | null): number | null {
  if (isoTime === null) {
    return lookup.lastIndex;
  }
  const time = toEpochSeconds(isoTime);
  const firstAfter = findFirstIndex(lookup.bars, (bar) => bar.closeTime > time);
  return firstAfter === 0 ? null : firstAfter - 1;
}
