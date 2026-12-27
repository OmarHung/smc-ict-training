import { describe, expect, test } from "vitest";

import {
  ACTIVE_FVG,
  BEARISH_MSS,
  BREAKER,
  BULLISH_BOS,
  FAIR_VALUE_GAPS,
  INTERNAL_SWING_HIGH,
  INVALIDATED_FVG,
  INVERSE_FVG,
  LATEST_DEALING_RANGE,
  LIQUIDITY,
  LONDON_SESSION,
  NEW_YORK_KILLZONE,
  NEW_YORK_SESSION,
  ORDER_BLOCK,
  ORDER_BLOCKS,
  SESSIONS,
  SILVER_BULLET,
  STRUCTURE,
} from "@/test/analysisFixtures";
import { CLOSED_CANDLES } from "@/test/marketFixtures";

import { toCandleBar } from "../candleBars";
import { createBarLookup, toEpochSeconds } from "./barLookup";
import {
  buildOverlayDrawing,
  EMPTY_OVERLAY_DRAWING,
  type EvidenceDisplay,
  type OverlayDrawing,
} from "./overlayDrawing";
import { listOverlayItems, type OverlayData, type OverlayItem } from "./overlayItems";
import type { OverlayLayer } from "./overlayLayers";

const DATA: OverlayData = {
  structure: STRUCTURE,
  fairValueGaps: FAIR_VALUE_GAPS,
  orderBlocks: ORDER_BLOCKS,
  liquidity: LIQUIDITY,
  dealingRange: LATEST_DEALING_RANGE,
  sessions: SESSIONS,
};

/** 12:00、13:00、14:00 三根 1H K 線（位置 0、1、2）。 */
const LOOKUP = createBarLookup(CLOSED_CANDLES.map(toCandleBar));
const NOON = toEpochSeconds("2026-12-25T12:00:00Z");
const ONE_PM = toEpochSeconds("2026-12-25T13:00:00Z");
const TWO_PM = toEpochSeconds("2026-12-25T14:00:00Z");

const HOURLY: EvidenceDisplay = {
  scope: { symbol: "BTC-USDT-SWAP", timeframe: "1H" },
  showsRates: true,
};
const FOUR_HOURLY: EvidenceDisplay = { ...HOURLY, scope: { ...HOURLY.scope, timeframe: "4H" } };

function draw(layers: readonly OverlayLayer[], data: OverlayData = DATA): OverlayDrawing {
  return buildOverlayDrawing(listOverlayItems(data, layers), LOOKUP, HOURLY);
}

function drawItems(items: readonly OverlayItem[], evidence = HOURLY): OverlayDrawing {
  return buildOverlayDrawing(items, LOOKUP, evidence);
}

describe("buildOverlayDrawing", () => {
  test.each([
    ["4H", FOUR_HOURLY, ["BOS ★ 57%"], ["FVG 47%"]],
    ["1H", HOURLY, ["BOS ☆ 52%"], ["FVG 49%"]],
    ["4H with the rates off", { ...FOUR_HOURLY, showsRates: false }, ["BOS ★"], ["FVG"]],
  ])("writes the evidence of a pattern behind its name on %s", (_name, evidence, breaks, zones) => {
    const structureBreak = { ...BULLISH_BOS, with_displacement: true };
    const zone = { ...ACTIVE_FVG, with_displacement: true };

    const { markers, rects } = drawItems(
      [
        { kind: "break", layer: "breaks", structureBreak },
        { kind: "zone", layer: "fvg", zone },
      ],
      evidence,
    );

    expect(markers.map((marker) => marker.text)).toEqual(breaks);
    expect(rects.map((rect) => rect.label)).toEqual(zones);
  });

  test("draws nothing when there is nothing to draw", () => {
    expect(draw([])).toEqual(EMPTY_OVERLAY_DRAWING);
  });

  test("marks a swing high above its candle and a swing low below, with its label", () => {
    const { markers, rects, segments } = draw(["swings"]);

    expect(markers).toEqual([
      { time: NOON, position: "belowBar", shape: "circle", tone: "neutral", text: "HL", size: 0.5, textPriority: 0 },
      { time: ONE_PM, position: "aboveBar", shape: "circle", tone: "neutral", text: "HH", size: 0.5, textPriority: 0 },
    ]);
    expect(rects).toEqual([]);
    expect(segments).toEqual([]);
  });

  test("names a swing by its kind when it is the first of its scope and has no label", () => {
    const first = { ...INTERNAL_SWING_HIGH, label: null };

    const { markers } = drawItems([{ kind: "swing", layer: "swings", swing: first }]);

    expect(markers.map((marker) => marker.text)).toEqual(["SH"]);
  });

  test("marks each break on its candle in the colour of its direction, internal ones with an i", () => {
    const { markers } = draw(["breaks"]);

    expect(markers).toEqual([
      { time: ONE_PM, position: "aboveBar", shape: "square", tone: "bearish", text: "iMSS", size: 1, textPriority: 1 },
      { time: TWO_PM, position: "belowBar", shape: "arrowUp", tone: "bullish", text: "BOS", size: 1, textPriority: 2 },
    ]);
  });

  test.each([
    ["bos", "bearish", "arrowDown", "iBOS"],
    ["choch", "bearish", "circle", "iCHoCH"],
    ["choch", "bullish", "circle", "iCHoCH"],
  ] as const)("draws a %s that is %s as a %s", (kind, direction, shape, text) => {
    const structureBreak = { ...BEARISH_MSS, kind, direction };

    const { markers } = drawItems([{ kind: "break", layer: "breaks", structureBreak }]);

    expect(markers).toEqual([expect.objectContaining({ shape, text, tone: direction })]);
  });

  test("draws the broken level from the swing it belongs to up to the breaking candle", () => {
    const { segments } = draw(["breaks"]);

    expect(segments).toEqual([
      { fromIndex: 0, toIndex: 1, price: 48990, tone: "bearish", style: "dashed", label: "" },
      { fromIndex: 0, toIndex: 2, price: 49030, tone: "bullish", style: "dashed", label: "" },
    ]);
  });

  test("draws nothing for a break whose candle is not loaded", () => {
    const structureBreak = { ...BULLISH_BOS, candle_time: "2026-12-25T11:00:00Z" };

    expect(drawItems([{ kind: "break", layer: "breaks", structureBreak }])).toEqual(
      EMPTY_OVERLAY_DRAWING,
    );
  });

  test("keeps the markers in time order, as the chart requires", () => {
    const { markers } = draw(["breaks", "swings"]);

    expect(markers.map((marker) => [marker.time, marker.text])).toEqual([
      [NOON, "HL"],
      [ONE_PM, "HH"],
      [ONE_PM, "iMSS"],
      [TWO_PM, "BOS"],
    ]);
  });

  test("draws each gap over the bars it existed on, fainter once it is no longer active", () => {
    const { rects } = draw(["fvg"]);

    expect(rects).toEqual([
      {
        fromIndex: 0,
        toIndex: 1,
        top: INVALIDATED_FVG.top,
        bottom: INVALIDATED_FVG.bottom,
        tone: "bullish",
        fillAlpha: 0.07,
        outline: null,
        label: "FVG",
        labelPosition: "top",
      },
      {
        fromIndex: 1,
        toIndex: 2,
        top: INVERSE_FVG.top,
        bottom: INVERSE_FVG.bottom,
        tone: "bearish",
        fillAlpha: 0.24,
        outline: "dashed",
        label: "IFVG",
        labelPosition: "topRight",
      },
      {
        fromIndex: 1,
        toIndex: 2,
        top: ACTIVE_FVG.top,
        bottom: ACTIVE_FVG.bottom,
        tone: "bearish",
        fillAlpha: 0.24,
        outline: null,
        label: "FVG",
        labelPosition: "topRight",
      },
    ]);
  });

  test("outlines order blocks with a solid line and breakers with a dashed one", () => {
    const { rects } = draw(["orderBlocks"]);

    expect(rects).toEqual([
      expect.objectContaining({ label: "BRK", outline: "dashed", tone: "bearish", fillAlpha: 0.24 }),
      expect.objectContaining({ label: "OB 47%", outline: "solid", tone: "bullish", fillAlpha: 0.14 }),
    ]);
    expect(rects[0]).toMatchObject({ top: BREAKER.top, bottom: BREAKER.bottom });
    expect(rects[1]).toMatchObject({ fromIndex: 0, toIndex: 2, top: ORDER_BLOCK.top });
  });

  test("leaves out a zone that lies entirely outside the loaded bars", () => {
    const zone = { ...ACTIVE_FVG, candle_time: "2026-12-25T15:00:00Z" };

    expect(drawItems([{ kind: "zone", layer: "fvg", zone }]).rects).toEqual([]);
  });

  test("draws each liquidity level until the bar that raided it, or to the last bar", () => {
    const { segments, markers } = draw(["liquidity"]);

    expect(segments).toEqual([
      { fromIndex: 0, toIndex: 1, price: 48975, tone: "neutral", style: "dotted", label: "PDL" },
      { fromIndex: 1, toIndex: 2, price: 49040, tone: "neutral", style: "dotted", label: "HH" },
    ]);
    expect(markers).toEqual([]);
  });

  test("draws the high, the low and the equilibrium of the dealing range, and its ote as a band", () => {
    const { segments, rects } = draw(["premiumDiscount"]);

    expect(segments).toEqual([
      { fromIndex: 0, toIndex: 2, price: 49040, tone: "neutral", style: "solid", label: "DR High" },
      { fromIndex: 0, toIndex: 2, price: 48980, tone: "neutral", style: "solid", label: "DR Low" },
      { fromIndex: 0, toIndex: 2, price: 49010, tone: "neutral", style: "dashed", label: "EQ" },
    ]);
    expect(rects).toEqual([
      {
        fromIndex: 0,
        toIndex: 2,
        top: 49002.92,
        bottom: 48992.6,
        tone: "bullish",
        fillAlpha: 0.1,
        outline: "dashed",
        label: "OTE",
        labelPosition: "top",
      },
    ]);
  });

  test("puts the higher ote price on top whichever way the range points", () => {
    const range = { ...LATEST_DEALING_RANGE, direction: "bearish" as const, ote_low: 49030, ote_high: 49020 };

    const { rects } = drawItems([{ kind: "dealingRange", layer: "premiumDiscount", range }]);

    expect(rects).toEqual([expect.objectContaining({ top: 49030, bottom: 49020, tone: "bearish" })]);
  });

  test("boxes a trading session from its first to its last candle and from its low to its high", () => {
    const { markers, rects, segments } = draw(["sessions"]);

    expect(rects).toEqual([
      {
        fromIndex: 0,
        toIndex: 1,
        top: NEW_YORK_SESSION.high,
        bottom: NEW_YORK_SESSION.low,
        tone: "session",
        fillAlpha: 0.06,
        outline: "solid",
        label: "new_york",
        labelPosition: "above",
      },
    ]);
    expect(markers).toEqual([]);
    expect(segments).toEqual([]);
  });

  test("draws nothing for a session none of whose candles are loaded", () => {
    const { rects } = drawItems([{ kind: "session", layer: "sessions", session: LONDON_SESSION }]);

    expect(rects).toEqual([]);
  });

  test("colours a box by the category of the session and keeps the names of nested boxes apart", () => {
    const { rects } = draw(["killzones"]);

    expect(rects).toEqual([
      {
        fromIndex: 1,
        toIndex: 1,
        top: SILVER_BULLET.high,
        bottom: SILVER_BULLET.low,
        tone: "macro",
        fillAlpha: 0.06,
        outline: "solid",
        label: "silver_bullet_am",
        labelPosition: "bottom",
      },
      {
        fromIndex: 0,
        toIndex: 2,
        top: NEW_YORK_KILLZONE.high,
        bottom: NEW_YORK_KILLZONE.low,
        tone: "killzone",
        fillAlpha: 0.06,
        outline: "solid",
        label: "new_york_killzone",
        labelPosition: "top",
      },
    ]);
  });

  test("takes the colour from the category, whatever the session is called", () => {
    const renamed = { ...NEW_YORK_SESSION, name: "silver_bullet_am" };

    const { rects } = drawItems([{ kind: "session", layer: "sessions", session: renamed }]);

    expect(rects).toEqual([expect.objectContaining({ tone: "session", label: "silver_bullet_am" })]);
  });
});
