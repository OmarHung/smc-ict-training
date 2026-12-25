import type { Setup } from "@/types/dataset";

import type { BarLookup } from "./barLookup";
import type { OverlayDrawing, OverlayRect, OverlaySegment } from "./overlayDrawing";
import { resolveSetupSpan } from "./overlaySpans";

/** 進場區域只是背景：比任何價格區域都淡，K 線與三條線才看得清楚。 */
const ENTRY_ZONE_ALPHA = 0.1;

/** 進場區域上的名稱。不認得的方向不猜，只寫 Setup。 */
const DIRECTION_NAMES: Readonly<Record<string, string>> = {
  long: "Long Setup",
  short: "Short Setup",
};
const UNKNOWN_DIRECTION_NAME = "Setup";

/** Setup 在圖上佔的價格範圍：進場區域、停損與停利之中最低到最高的價位。 */
export function resolveSetupPriceRange(setup: Setup): { low: number; high: number } {
  const prices = [setup.entry_zone.low, setup.entry_zone.high, setup.stop_loss, setup.take_profit];
  return { low: Math.min(...prices), high: Math.max(...prices) };
}

/**
 * Setup：進場區域是一塊淡色的色帶，進場價、停損與停利是三條水平線，各用自己的色調；
 * 橫向從成立之後的第一根畫到結果確定的那一根。不在載入範圍內的不畫。
 */
export function drawSetup(setup: Setup, lookup: BarLookup): Partial<OverlayDrawing> {
  const span = resolveSetupSpan(setup, lookup);
  if (span === null) {
    return {};
  }
  const entryZone: OverlayRect = {
    ...span,
    top: Math.max(setup.entry_zone.low, setup.entry_zone.high),
    bottom: Math.min(setup.entry_zone.low, setup.entry_zone.high),
    tone: "entry",
    fillAlpha: ENTRY_ZONE_ALPHA,
    outline: null,
    label: DIRECTION_NAMES[setup.direction] ?? UNKNOWN_DIRECTION_NAME,
    labelPosition: "top",
  };
  const line = (
    price: number,
    tone: OverlaySegment["tone"],
    style: OverlaySegment["style"],
    label: string,
  ): OverlaySegment => ({ ...span, price, tone, style, label });

  return {
    rects: [entryZone],
    segments: [
      line(setup.entry_price, "entry", "solid", "Entry"),
      line(setup.stop_loss, "stopLoss", "dashed", "SL"),
      line(setup.take_profit, "takeProfit", "dashed", "TP"),
    ],
  };
}
