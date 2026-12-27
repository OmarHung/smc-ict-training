import { describe, expect, test } from "vitest";

import { LONG_SETUP, UNFILLED_SETUP } from "@/test/datasetFixtures";
import { CLOSED_CANDLES } from "@/test/marketFixtures";
import type { Setup } from "@/types/dataset";

import { toCandleBar } from "../candleBars";
import { createBarLookup } from "./barLookup";
import { buildOverlayDrawing, type OverlayDrawing } from "./overlayDrawing";
import { listSetupItems } from "./overlayItems";

/** 12:00、13:00、14:00 三根 1H K 線（位置 0、1、2）。 */
const LOOKUP = createBarLookup(CLOSED_CANDLES.map(toCandleBar));

const EVIDENCE = {
  scope: { symbol: "BTC-USDT-SWAP", timeframe: "1H" },
  showsRates: true,
} as const;

function draw(...setups: Setup[]): OverlayDrawing {
  return buildOverlayDrawing(listSetupItems(setups), LOOKUP, EVIDENCE);
}

describe("drawing a setup", () => {
  test("shades the entry zone for as long as the setup was open", () => {
    const { rects } = draw(LONG_SETUP);

    expect(rects).toEqual([
      expect.objectContaining({
        fromIndex: 1,
        toIndex: 2,
        top: 49010,
        bottom: 48990,
        tone: "entry",
        outline: null,
        label: "Long Setup",
        labelPosition: "top",
      }),
    ]);
  });

  test("keeps the entry zone faint so the candles stay readable", () => {
    const [zone] = draw(LONG_SETUP).rects;

    expect(zone.fillAlpha).toBeGreaterThan(0);
    expect(zone.fillAlpha).toBeLessThan(0.2);
  });

  test("draws the entry, the stop and the target as three lines over the same bars, each in its own tone", () => {
    const { segments } = draw(LONG_SETUP);

    expect(segments).toEqual([
      { fromIndex: 1, toIndex: 2, price: 49000, tone: "entry", style: "solid", label: "Entry" },
      { fromIndex: 1, toIndex: 2, price: 48960, tone: "stopLoss", style: "dashed", label: "SL" },
      { fromIndex: 1, toIndex: 2, price: 49080, tone: "takeProfit", style: "dashed", label: "TP" },
    ]);
  });

  test("names a short setup as such, with its stop above its target", () => {
    const { rects, segments } = draw(UNFILLED_SETUP);

    expect(rects.map((rect) => rect.label)).toEqual(["Short Setup"]);
    expect(segments.map((segment) => [segment.label, segment.price])).toEqual([
      ["Entry", 49060],
      ["SL", 49100],
      ["TP", 48980],
    ]);
  });

  test("still draws a setup whose direction it does not know, without guessing a name for it", () => {
    const { rects } = draw({ ...LONG_SETUP, direction: "flat" });

    expect(rects.map((rect) => rect.label)).toEqual(["Setup"]);
  });

  test("puts no marker on the candles: the lines are the whole drawing", () => {
    expect(draw(LONG_SETUP, UNFILLED_SETUP).markers).toEqual([]);
  });

  test("draws nothing for a setup that lies outside the loaded candles", () => {
    const over: Setup = {
      ...LONG_SETUP,
      label: null,
      detected_at: "2026-12-25T09:00:00Z",
      expires_at: "2026-12-25T11:00:00Z",
    };

    expect(draw(over)).toEqual({ markers: [], rects: [], segments: [] });
  });
});
