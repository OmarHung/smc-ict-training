import { describe, expect, test } from "vitest";

import {
  ACTIVE_FVG,
  BEARISH_MSS,
  BREAKER,
  EXTERNAL_SWING_HIGH,
  FAIR_VALUE_GAPS,
  INTACT_LEVEL,
  INVERSE_FVG,
  LATEST_DEALING_RANGE,
  LIQUIDITY,
  NEW_YORK_KILLZONE,
  NEW_YORK_SESSION,
  ORDER_BLOCK,
  ORDER_BLOCKS,
  SESSIONS,
  SILVER_BULLET,
  STRUCTURE,
} from "@/test/analysisFixtures";
import { CHART_SETUPS, LONG_SETUP, UNFILLED_SETUP } from "@/test/datasetFixtures";
import { CLOSED_CANDLES } from "@/test/marketFixtures";

import { toCandleBar } from "../candleBars";
import { createBarLookup, toEpochSeconds } from "./barLookup";
import { findOverlayHits, type OverlayClick } from "./overlayHits";
import { listOverlayItems, listSetupItems, type OverlayData, type OverlayItem } from "./overlayItems";
import { OVERLAY_LAYERS, type OverlayLayer } from "./overlayLayers";

const DATA: OverlayData = {
  structure: STRUCTURE,
  fairValueGaps: FAIR_VALUE_GAPS,
  orderBlocks: ORDER_BLOCKS,
  liquidity: LIQUIDITY,
  dealingRange: LATEST_DEALING_RANGE,
  sessions: SESSIONS,
};

/** 12:00、13:00、14:00 三根 1H K 線。 */
const LOOKUP = createBarLookup(CLOSED_CANDLES.map(toCandleBar));

function clickAt(isoTime: string, price: number, tolerance = 0): OverlayClick {
  return { time: toEpochSeconds(isoTime), price, tolerance };
}

function hitsOf(click: OverlayClick, layers: readonly OverlayLayer[] = OVERLAY_LAYERS): OverlayItem[] {
  return findOverlayHits(listOverlayItems(DATA, layers), LOOKUP, click);
}

describe("findOverlayHits", () => {
  test("finds the events on the clicked candle whatever the clicked price is", () => {
    const hits = hitsOf(clickAt("2026-12-25T13:00:00Z", 1), ["swings", "breaks"]);

    expect(hits).toEqual([
      { kind: "swing", layer: "swings", swing: EXTERNAL_SWING_HIGH },
      { kind: "break", layer: "breaks", structureBreak: BEARISH_MSS },
    ]);
  });

  test("finds no event on a candle where none happened", () => {
    const structure = { ...STRUCTURE, swings: [], breaks: [BEARISH_MSS] };
    const items = listOverlayItems({ ...DATA, structure }, ["swings", "breaks"]);

    expect(findOverlayHits(items, LOOKUP, clickAt("2026-12-25T14:00:00Z", 49000))).toEqual([]);
  });

  test("finds the zones that existed at the clicked candle and contain the clicked price", () => {
    const hits = hitsOf(clickAt("2026-12-25T13:00:00Z", 49010), ["fvg", "orderBlocks"]);

    expect(hits).toEqual([
      { kind: "zone", layer: "fvg", zone: ACTIVE_FVG },
      { kind: "zone", layer: "orderBlocks", zone: BREAKER },
      { kind: "zone", layer: "orderBlocks", zone: ORDER_BLOCK },
    ]);
  });

  test("leaves out a zone that had already ended at the clicked candle", () => {
    const hits = hitsOf(clickAt("2026-12-25T14:00:00Z", 48980), ["fvg"]);

    expect(hits).toEqual([{ kind: "zone", layer: "fvg", zone: INVERSE_FVG }]);
  });

  test("leaves out a zone that had not formed yet at the clicked candle", () => {
    expect(hitsOf(clickAt("2026-12-25T12:00:00Z", 49010), ["fvg"])).toEqual([]);
  });

  test("leaves out a zone when the clicked price is outside it", () => {
    expect(hitsOf(clickAt("2026-12-25T13:00:00Z", 49021), ["fvg"])).toEqual([]);
  });

  test("finds a liquidity level when the click is within the tolerance of its price", () => {
    const near = hitsOf(clickAt("2026-12-25T14:00:00Z", 49036, 6), ["liquidity"]);
    const far = hitsOf(clickAt("2026-12-25T14:00:00Z", 49036, 2), ["liquidity"]);

    expect(near).toEqual([{ kind: "level", layer: "liquidity", level: INTACT_LEVEL }]);
    expect(far).toEqual([]);
  });

  test("leaves out a liquidity level that was already raided at the clicked candle", () => {
    expect(hitsOf(clickAt("2026-12-25T14:00:00Z", 48975, 6), ["liquidity"])).toEqual([]);
  });

  test("finds the dealing range when the click is between its high and its low", () => {
    const inside = hitsOf(clickAt("2026-12-25T13:00:00Z", 49010), ["premiumDiscount"]);
    const outside = hitsOf(clickAt("2026-12-25T13:00:00Z", 49100), ["premiumDiscount"]);

    expect(inside).toEqual([
      { kind: "dealingRange", layer: "premiumDiscount", range: LATEST_DEALING_RANGE },
    ]);
    expect(outside).toEqual([]);
  });

  test("finds the sessions whose box holds the clicked candle and price", () => {
    const hits = hitsOf(clickAt("2026-12-25T13:00:00Z", 49010), ["sessions", "killzones"]);

    expect(hits).toEqual([
      { kind: "session", layer: "sessions", session: NEW_YORK_SESSION },
      { kind: "session", layer: "killzones", session: SILVER_BULLET },
      { kind: "session", layer: "killzones", session: NEW_YORK_KILLZONE },
    ]);
  });

  test("leaves out a session that was over, or had not begun, at the clicked candle", () => {
    const hits = hitsOf(clickAt("2026-12-25T14:00:00Z", 49010), ["sessions", "killzones"]);

    expect(hits).toEqual([{ kind: "session", layer: "killzones", session: NEW_YORK_KILLZONE }]);
  });

  test("leaves out a session when the clicked price is above its high or below its low", () => {
    expect(hitsOf(clickAt("2026-12-25T13:00:00Z", 49050), ["sessions", "killzones"])).toEqual([]);
    expect(hitsOf(clickAt("2026-12-25T13:00:00Z", 48970), ["sessions", "killzones"])).toEqual([]);
  });

  test("only looks at the layers that are switched on", () => {
    expect(hitsOf(clickAt("2026-12-25T13:00:00Z", 49010), [])).toEqual([]);
  });

  test("finds nothing when the clicked time is not a loaded candle", () => {
    expect(hitsOf(clickAt("2026-12-25T18:00:00Z", 49010))).toEqual([]);
  });
});

describe("findOverlayHits on setups", () => {
  function setupHits(click: OverlayClick): string[] {
    return findOverlayHits(listSetupItems(CHART_SETUPS), LOOKUP, click).map((item) =>
      item.kind === "setup" ? item.setup.setup_id : item.kind,
    );
  }

  test("finds a setup while it is open, anywhere between its stop and its target", () => {
    expect(setupHits(clickAt("2026-12-25T13:00:00Z", 49000))).toEqual([LONG_SETUP.setup_id]);
    expect(setupHits(clickAt("2026-12-25T13:00:00Z", 48960))).toEqual([LONG_SETUP.setup_id]);
    expect(setupHits(clickAt("2026-12-25T13:00:00Z", 49080))).toEqual([LONG_SETUP.setup_id]);
  });

  test("finds a short setup too, whose stop is above its target", () => {
    expect(setupHits(clickAt("2026-12-25T14:00:00Z", 49095))).toEqual([UNFILLED_SETUP.setup_id]);
  });

  test("finds every setup that is open at the clicked candle and price", () => {
    expect(setupHits(clickAt("2026-12-25T14:00:00Z", 49060))).toEqual([
      LONG_SETUP.setup_id,
      UNFILLED_SETUP.setup_id,
    ]);
  });

  test("does not find a setup on a candle before it formed", () => {
    expect(setupHits(clickAt("2026-12-25T12:00:00Z", 49000))).toEqual([]);
  });

  test("does not find a setup beyond its stop or its target, unless the click is within tolerance", () => {
    expect(setupHits(clickAt("2026-12-25T13:00:00Z", 49090))).toEqual([]);
    expect(setupHits(clickAt("2026-12-25T13:00:00Z", 48950))).toEqual([]);
    expect(setupHits(clickAt("2026-12-25T13:00:00Z", 49090, 10))).toEqual([LONG_SETUP.setup_id]);
  });
});
