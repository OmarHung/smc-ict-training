import { describe, expect, test } from "vitest";

import {
  ACTIVE_FVG,
  BEARISH_CHOCH,
  BEARISH_MSS,
  BREAKER,
  BULLISH_BOS,
  EXTERNAL_SWING_HIGH,
  FAIR_VALUE_GAPS,
  INTACT_LEVEL,
  INTERNAL_SWING_HIGH,
  INTERNAL_SWING_LOW,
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
  SWEPT_LEVEL,
} from "@/test/analysisFixtures";

import { CHART_SETUPS, LONG_SETUP, UNFILLED_SETUP } from "@/test/datasetFixtures";

import {
  EMPTY_OVERLAY_DATA,
  listOverlayItems,
  listSetupItems,
  type OverlayData,
} from "./overlayItems";
import { OVERLAY_LAYERS } from "./overlayLayers";

const DATA: OverlayData = {
  structure: STRUCTURE,
  fairValueGaps: FAIR_VALUE_GAPS,
  orderBlocks: ORDER_BLOCKS,
  liquidity: LIQUIDITY,
  dealingRange: LATEST_DEALING_RANGE,
  sessions: SESSIONS,
};

describe("listOverlayItems", () => {
  test("lists nothing while no layer is switched on", () => {
    expect(listOverlayItems(DATA, [])).toEqual([]);
  });

  test("lists nothing for a layer whose results have not arrived", () => {
    expect(listOverlayItems(EMPTY_OVERLAY_DATA, OVERLAY_LAYERS)).toEqual([]);
  });

  test("lists only the results of the layers that are switched on, in layer order", () => {
    const items = listOverlayItems(DATA, ["orderBlocks", "fvg"]);

    expect(items).toEqual([
      { kind: "zone", layer: "fvg", zone: INVALIDATED_FVG },
      { kind: "zone", layer: "fvg", zone: INVERSE_FVG },
      { kind: "zone", layer: "fvg", zone: ACTIVE_FVG },
      { kind: "zone", layer: "orderBlocks", zone: BREAKER },
      { kind: "zone", layer: "orderBlocks", zone: ORDER_BLOCK },
    ]);
  });

  test("keeps the external swing when the same candle is reported at both scopes", () => {
    const items = listOverlayItems(DATA, ["swings"]);

    expect(items).toEqual([
      { kind: "swing", layer: "swings", swing: INTERNAL_SWING_LOW },
      { kind: "swing", layer: "swings", swing: EXTERNAL_SWING_HIGH },
    ]);
    expect(STRUCTURE.swings).toContain(INTERNAL_SWING_HIGH);
  });

  test("shows a market structure shift once, without the choch reported for the same break", () => {
    const items = listOverlayItems(DATA, ["breaks"]);

    expect(items).toEqual([
      { kind: "break", layer: "breaks", structureBreak: BEARISH_MSS },
      { kind: "break", layer: "breaks", structureBreak: BULLISH_BOS },
    ]);
  });

  test("keeps a choch that has no market structure shift of its own", () => {
    const structure = { ...STRUCTURE, breaks: [BEARISH_CHOCH, BULLISH_BOS] };

    const items = listOverlayItems({ ...DATA, structure }, ["breaks"]);

    expect(items.map((item) => item.kind === "break" && item.structureBreak.kind)).toEqual([
      "choch",
      "bos",
    ]);
  });

  test("keeps the external liquidity level when the same swing is reported at both scopes", () => {
    const external = { ...INTACT_LEVEL, id: 18190, scope: "external" };
    const liquidity = { ...LIQUIDITY, levels: [SWEPT_LEVEL, INTACT_LEVEL, external] };

    const items = listOverlayItems({ ...DATA, liquidity }, ["liquidity"]);

    expect(items).toEqual([
      { kind: "level", layer: "liquidity", level: SWEPT_LEVEL },
      { kind: "level", layer: "liquidity", level: external },
    ]);
  });

  test("lists the dealing range in effect, and nothing when the run has none yet", () => {
    expect(listOverlayItems(DATA, ["premiumDiscount"])).toEqual([
      { kind: "dealingRange", layer: "premiumDiscount", range: LATEST_DEALING_RANGE },
    ]);
    expect(listOverlayItems({ ...DATA, dealingRange: null }, ["premiumDiscount"])).toEqual([]);
  });

  test("lists the trading sessions on their own layer, without kill zones and macros", () => {
    expect(listOverlayItems(DATA, ["sessions"])).toEqual([
      { kind: "session", layer: "sessions", session: LONDON_SESSION },
      { kind: "session", layer: "sessions", session: NEW_YORK_SESSION },
    ]);
  });

  test("lists kill zones and macros together on the other layer", () => {
    expect(listOverlayItems(DATA, ["killzones"])).toEqual([
      { kind: "session", layer: "killzones", session: SILVER_BULLET },
      { kind: "session", layer: "killzones", session: NEW_YORK_KILLZONE },
    ]);
  });

  test("goes by the category of a session, not by its name, which the run's configuration decides", () => {
    const renamed = { ...NEW_YORK_KILLZONE, name: "asia" };
    const sessions = { ...SESSIONS, sessions: [renamed] };

    expect(listOverlayItems({ ...DATA, sessions }, ["sessions"])).toEqual([]);
    expect(listOverlayItems({ ...DATA, sessions }, ["killzones"])).toEqual([
      { kind: "session", layer: "killzones", session: renamed },
    ]);
  });

  test("never lists the opening prices, which the chart does not draw yet", () => {
    const items = listOverlayItems(DATA, OVERLAY_LAYERS);

    expect(SESSIONS.opens).not.toHaveLength(0);
    expect(items.filter((item) => item.kind === "session")).toHaveLength(SESSIONS.sessions.length);
  });
});

describe("listSetupItems", () => {
  test("lists one marker per setup on the setup layer, in the order they came", () => {
    expect(listSetupItems(CHART_SETUPS)).toEqual([
      { kind: "setup", layer: "setups", setup: LONG_SETUP },
      { kind: "setup", layer: "setups", setup: UNFILLED_SETUP },
    ]);
  });

  test("lists nothing when the dataset has no setup in the window", () => {
    expect(listSetupItems([])).toEqual([]);
  });

  test("is never part of the analysis markers, even with every layer on", () => {
    const kinds = listOverlayItems(DATA, OVERLAY_LAYERS).map((item) => item.kind);

    expect(kinds).not.toContain("setup");
  });
});
