import type { OverlayClick } from "./overlayHits";

/** 點選價位（水平線）時容許的誤差：游標離線這麼多像素以內都算點到。 */
export const HIT_TOLERANCE_PX = 6;

/** K 線所在的 pane；成交量在下一個 pane，點那裡不算點選價格。 */
const PRICE_PANE_INDEX = 0;

/** 圖表回報的一次點選（`subscribeClick` 的參數裡用得到的部分）。 */
export interface ChartClick {
  /**
   * 被點的那一根 K 線的時間；點在沒有 K 線的地方時沒有值。
   * 這張圖只使用 UTC 時間戳（數字），圖表的其他時間型別一律不處理。
   */
  time?: unknown;
  point?: { x: number; y: number };
  paneIndex?: number;
}

/**
 * 把圖表的點選換成「哪一根 K 線、什麼價格」。
 * 點在沒有 K 線的地方、成交量的 pane，或換算不出價格時回傳 null。
 *
 * @param priceAt 把 pane 裡的 y 座標換成價格（K 線 series 的 `coordinateToPrice`）
 */
export function toOverlayClick(
  click: ChartClick,
  priceAt: (y: number) => number | null,
): OverlayClick | null {
  const { time, point, paneIndex = PRICE_PANE_INDEX } = click;
  if (typeof time !== "number" || point === undefined || paneIndex !== PRICE_PANE_INDEX) {
    return null;
  }
  const price = priceAt(point.y);
  const nearbyPrice = priceAt(point.y + HIT_TOLERANCE_PX);
  if (price === null || nearbyPrice === null) {
    return null;
  }
  return { time, price, tolerance: Math.abs(price - nearbyPrice) };
}
