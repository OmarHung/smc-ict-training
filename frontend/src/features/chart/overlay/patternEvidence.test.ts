import { describe, expect, test } from "vitest";

import { ACTIVE_FVG, BEARISH_MSS, BULLISH_BOS, INTERNAL_SWING_HIGH } from "@/test/analysisFixtures";
import type { StructureBreak } from "@/types/analysis";

import { breakEvidence, itemEvidence } from "./patternEvidence";

const HOURLY: StructureBreak = { ...BULLISH_BOS, with_displacement: true };
const FOUR_HOURLY: StructureBreak = { ...HOURLY, candle_time: "2026-12-25T11:00:00Z" };
const QUARTER: StructureBreak = { ...HOURLY, candle_time: "2026-12-25T14:45:00Z" };

describe("breakEvidence", () => {
  test.each([
    ["1H external BOS with displacement", HOURLY, "supported"],
    ["4H external BOS with displacement", FOUR_HOURLY, "supported"],
    ["15m external BOS with displacement", QUARTER, "unproven"],
    ["BOS without displacement", BULLISH_BOS, "unproven"],
    ["internal BOS", { ...HOURLY, scope: "internal" }, "unproven"],
    ["CHoCH", { ...HOURLY, kind: "choch" }, "unproven"],
    ["1H MSS after a sweep", { ...BEARISH_MSS, after_sweep: true }, "faded"],
    ["MSS without a sweep", { ...BEARISH_MSS, after_sweep: false }, "unproven"],
  ] as [string, StructureBreak, string][])("%s", (_name, structureBreak, expected) => {
    expect(breakEvidence(structureBreak)).toBe(expected);
  });
});

describe("itemEvidence", () => {
  test("marks price zones as unproven and leaves descriptive items without a verdict", () => {
    expect(itemEvidence({ kind: "zone", layer: "fvg", zone: ACTIVE_FVG })).toBe("unproven");
    expect(itemEvidence({ kind: "break", layer: "breaks", structureBreak: HOURLY })).toBe("supported");
    expect(itemEvidence({ kind: "swing", layer: "swings", swing: INTERNAL_SWING_HIGH })).toBeNull();
  });
});
