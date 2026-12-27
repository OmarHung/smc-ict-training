import { describe, expect, test } from "vitest";

import { ACTIVE_FVG, BEARISH_MSS, BULLISH_BOS, INTERNAL_SWING_HIGH, ORDER_BLOCK } from "@/test/analysisFixtures";
import type { StructureBreak, Zone } from "@/types/analysis";

import type { OverlayItem } from "./overlayItems";
import {
  breakEvenRate,
  describeCost,
  describeCount,
  evidenceSuffix,
  formatR,
  formatRate,
  itemEvidence,
  listEvidence,
  type EvidenceScope,
} from "./patternEvidence";

const H1: EvidenceScope = { symbol: "BTC-USDT-SWAP", timeframe: "1H" };
const H4: EvidenceScope = { symbol: "ETH-USDT-SWAP", timeframe: "4H" };
const BOS: StructureBreak = { ...BULLISH_BOS, with_displacement: true };
const FVG: Zone = { ...ACTIVE_FVG, with_displacement: true };

function asBreak(structureBreak: StructureBreak): OverlayItem {
  return { kind: "break", layer: "breaks", structureBreak };
}

function asZone(zone: Zone): OverlayItem {
  return { kind: "zone", layer: "fvg", zone };
}

describe("evidenceSuffix", () => {
  test.each([
    ["4H BOS with displacement", asBreak(BOS), H4, " ★ 57%"],
    ["1H BOS with displacement", asBreak(BOS), H1, " ☆ 52%"],
    ["external CHoCH", asBreak({ ...BOS, kind: "choch" }), H1, " 45%"],
    ["internal MSS after a sweep", asBreak({ ...BEARISH_MSS, after_sweep: true }), H1, " ☆ 49%"],
    ["FVG with displacement", asZone(FVG), H4, " 47%"],
    ["order block", asZone(ORDER_BLOCK), H1, " 47%"],
    ["MSS without a sweep", asBreak({ ...BEARISH_MSS, after_sweep: false }), H1, ""],
    ["BOS without displacement", asBreak(BULLISH_BOS), H4, ""],
    ["internal BOS", asBreak({ ...BOS, scope: "internal" }), H4, ""],
    ["FVG without displacement", asZone(ACTIVE_FVG), H4, ""],
    ["inverse FVG", asZone({ ...FVG, kind: "inverse_fvg" }), H4, ""],
    ["untested timeframe", asBreak(BOS), { ...H4, timeframe: "15m" }, ""],
    ["untested symbol", asBreak(BOS), { ...H4, symbol: "SOL-USDT-SWAP" }, ""],
  ] as [string, OverlayItem, EvidenceScope, string][])("%s", (_name, item, scope, expected) => {
    expect(evidenceSuffix(item, scope, true)).toBe(expected);
  });

  test("keeps the mark when the rates are switched off", () => {
    expect(evidenceSuffix(asBreak(BOS), H4, false)).toBe(" ★");
    expect(evidenceSuffix(asZone(FVG), H4, false)).toBe("");
  });
});

describe("itemEvidence", () => {
  test("leaves descriptive items without evidence", () => {
    expect(itemEvidence({ kind: "swing", layer: "swings", swing: INTERNAL_SWING_HIGH }, H1)).toBeNull();
  });

  test("warns that order blocks were tested with a stricter rule", () => {
    const evidence = itemEvidence(asZone(ORDER_BLOCK), H1);

    expect(evidence?.kind === "tested" && evidence.notes.join("")).toContain("protected");
  });
});

describe("listEvidence", () => {
  test("puts the strongest evidence first and is empty where nothing was tested", () => {
    const patterns = listEvidence(H4).map((row) => row.pattern);

    expect(patterns.slice(0, 2)).toEqual(["bos_displacement", "displacement"]);
    expect(listEvidence(H1)).toHaveLength(8);
    expect(listEvidence({ ...H1, timeframe: "1D" })).toEqual([]);
  });
});

describe("evidence wording", () => {
  const [row] = listEvidence(H4);

  test("judges the cost by the whole range", () => {
    expect(describeCost({ ...row, netRLow: 0.01, netRHigh: 0.2 })).toBe("過去平均有賺");
    expect(describeCost(row)).toBe("不能確認有賺");
    expect(describeCost({ ...row, netRLow: -0.2, netRHigh: -0.01 })).toBe("過去平均是賠的");
  });

  test("flags small samples and formats numbers", () => {
    expect(describeCount(row)).toBe("174 次（次數少）");
    expect(describeCount({ ...row, count: 200 })).toBe("200 次");
    expect([formatR(0.101), formatR(-0.14), formatR(-0.001)]).toEqual(["+0.10R", "-0.14R", "0.00R"]);
    expect(formatRate(breakEvenRate("15m"))).toBe("—");
  });
});
