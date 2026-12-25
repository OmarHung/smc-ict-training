import { describe, expect, test } from "vitest";

import { CLOSED_CANDLES, UNCLOSED_CANDLE } from "@/test/marketFixtures";

import { toCandleBar } from "../candleBars";
import { resolveOverlayWindow } from "./overlayWindow";

const BARS = CLOSED_CANDLES.map(toCandleBar);

describe("resolveOverlayWindow", () => {
  test("starts at the open of the first loaded bar", () => {
    expect(resolveOverlayWindow(BARS)?.start).toBe("2026-12-25T12:00:00.000Z");
  });

  test("ends just after the close of the last bar, because the end is exclusive", () => {
    // 最後一根在 15:00 收盤；在那個時刻確認的結果（confirmed_at = 15:00）要查得到。
    expect(resolveOverlayWindow(BARS)?.end).toBe("2026-12-25T15:00:01.000Z");
  });

  test("covers an unclosed last bar up to its scheduled close", () => {
    const bars = [...BARS, toCandleBar(UNCLOSED_CANDLE)];

    expect(resolveOverlayWindow(bars)?.end).toBe("2026-12-25T16:00:01.000Z");
  });

  test("has no window while no bar is loaded", () => {
    expect(resolveOverlayWindow([])).toBeNull();
  });
});
