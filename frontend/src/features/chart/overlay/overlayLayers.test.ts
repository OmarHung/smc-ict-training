import { describe, expect, test } from "vitest";

import {
  ANALYSIS_LAYERS,
  DEFAULT_OVERLAY_LAYERS,
  listNeededSources,
  OVERLAY_LAYER_LABELS,
  OVERLAY_LAYERS,
  SETUP_LAYER,
} from "./overlayLayers";

describe("overlay layers", () => {
  test("offers one switch for every kind of analysis marker", () => {
    expect(ANALYSIS_LAYERS.map((layer) => OVERLAY_LAYER_LABELS[layer])).toEqual([
      "Swing",
      "BOS / CHoCH / MSS",
      "FVG",
      "Order Block / Breaker",
      "流動性",
      "Premium / Discount",
      "交易時段 Session",
      "Kill Zone / Macro",
    ]);
  });

  test("adds the setup layer after the analysis layers", () => {
    expect(OVERLAY_LAYERS).toEqual([...ANALYSIS_LAYERS, SETUP_LAYER]);
    expect(OVERLAY_LAYER_LABELS[SETUP_LAYER]).toBe("Setup");
  });

  test("leaves the setup layer off until it is asked for", () => {
    expect(DEFAULT_OVERLAY_LAYERS).not.toContain(SETUP_LAYER);
  });

  test("starts with only a few layers on so the chart stays readable", () => {
    expect(DEFAULT_OVERLAY_LAYERS).toEqual(["breaks", "fvg", "orderBlocks"]);
    expect(DEFAULT_OVERLAY_LAYERS.length).toBeLessThan(OVERLAY_LAYERS.length);
  });
});

describe("listNeededSources", () => {
  test("asks for the structure once when both swings and breaks are on", () => {
    expect(listNeededSources(["swings", "breaks"])).toEqual(["structure"]);
  });

  test("asks only for the results of the layers that are on", () => {
    expect(listNeededSources(["fvg", "liquidity"])).toEqual(["fvg", "liquidity"]);
    expect(listNeededSources(["orderBlocks"])).toEqual(["orderBlocks"]);
  });

  test("needs no windowed query for premium / discount, which comes with the run lookup", () => {
    expect(listNeededSources(["premiumDiscount"])).toEqual([]);
  });

  test("asks for the sessions once when both the sessions and the kill zones are on", () => {
    expect(listNeededSources(["sessions", "killzones"])).toEqual(["sessions"]);
    expect(listNeededSources(["killzones"])).toEqual(["sessions"]);
  });

  test("needs no analysis result for the setup layer, which reads a dataset instead", () => {
    expect(listNeededSources([SETUP_LAYER])).toEqual([]);
  });

  test("asks for nothing when every layer is off", () => {
    expect(listNeededSources([])).toEqual([]);
  });
});
