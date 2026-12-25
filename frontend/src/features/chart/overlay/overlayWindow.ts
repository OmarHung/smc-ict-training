import type { CandleBar } from "../candleBars";

const MS_PER_SECOND = 1000;

/**
 * 後端的 `end` 不包含在視窗內，而結果的 `confirmed_at` 是 K 線的收盤時間：
 * 最後一根 K 線收盤時確認的結果，`confirmed_at` 剛好等於它的收盤時間。
 * 視窗的終點往後多一秒，才查得到這些結果。
 */
const END_PADDING_SECONDS = 1;

/** 每個結果查詢最多取回幾筆（後端的上限）；超過時後端只回傳最新的這麼多筆，並在 `meta.truncated` 標示。 */
export const OVERLAY_RESULT_LIMIT = 5000;

/** 結果查詢的視窗（ISO 8601）。 */
export interface OverlayWindow {
  /** 起點（含）：第一根 K 線的開盤時間。 */
  start: string;
  /** 終點（不含）：最後一根 K 線的收盤時間再多一秒。 */
  end: string;
}

function toIso(epochSeconds: number): string {
  return new Date(epochSeconds * MS_PER_SECOND).toISOString();
}

/** 只查詢已經載入的 K 線範圍；還沒有 K 線時回傳 null。 */
export function resolveOverlayWindow(bars: readonly CandleBar[]): OverlayWindow | null {
  const first = bars[0];
  const last = bars[bars.length - 1];
  if (first === undefined || last === undefined) {
    return null;
  }
  return { start: toIso(first.time), end: toIso(last.closeTime + END_PADDING_SECONDS) };
}
