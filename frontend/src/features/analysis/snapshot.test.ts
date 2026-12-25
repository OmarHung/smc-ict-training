import { describe, expect, test } from "vitest";

import { HOURLY_SUMMARY, SNAPSHOT } from "@/test/analysisFixtures";

import {
  describePremiumDiscount,
  describeRangePosition,
  describeSnapshot,
  describeStructure,
  findBiasTimeframe,
  listSnapshotRows,
  presentDirection,
} from "./snapshot";

describe("listSnapshotRows", () => {
  test("orders the timeframes from the largest to the smallest", () => {
    const rows = listSnapshotRows(SNAPSHOT);

    expect(rows.map((row) => row.timeframe)).toEqual(["1D", "1H", "15m"]);
  });

  test("keeps the as_of of every timeframe next to its own summary", () => {
    const rows = listSnapshotRows(SNAPSHOT);

    expect(rows.map((row) => [row.timeframe, row.summary.as_of])).toEqual([
      ["1D", "2026-12-25T00:00:00Z"],
      ["1H", "2026-12-25T16:00:00Z"],
      ["15m", "2026-12-25T16:45:00Z"],
    ]);
  });
});

describe("findBiasTimeframe", () => {
  test("is the largest timeframe that has an analysis, which decides market_bias by default", () => {
    expect(findBiasTimeframe(SNAPSHOT)).toBe("1D");
  });

  test("is null when the snapshot has no timeframe", () => {
    expect(findBiasTimeframe({ ...SNAPSHOT, timeframes: {} })).toBeNull();
  });
});

describe("presentDirection", () => {
  test.each([
    ["bullish", { label: "偏多 Bullish", tone: "positive" }],
    ["bearish", { label: "偏空 Bearish", tone: "negative" }],
    ["neutral", { label: "中性 Neutral", tone: "neutral" }],
  ])("presents %s with its own label and tone", (code, expected) => {
    expect(presentDirection(code)).toEqual(expected);
  });

  test("shows a code the frontend has never seen as it is", () => {
    expect(presentDirection("ranging")).toEqual({ label: "ranging", tone: "muted" });
  });

  test("has nothing to present while the direction is unknown", () => {
    expect(presentDirection(null)).toBeNull();
  });
});

describe("describeRangePosition", () => {
  test("shows where the last close sits inside the dealing range as a percentage", () => {
    expect(describeRangePosition(0.5044930417495042)).toBe("50.4%");
    expect(describeRangePosition(0.2047804585643608)).toBe("20.5%");
  });

  test("keeps a position outside the range as the backend reported it", () => {
    expect(describeRangePosition(1.08)).toBe("108.0%");
    expect(describeRangePosition(-0.05)).toBe("-5.0%");
  });

  test("has nothing to show while there is no dealing range", () => {
    expect(describeRangePosition(null)).toBeNull();
  });
});

describe("describeSnapshot", () => {
  test("says how many timeframes are covered and that each has its own as_of", () => {
    expect(describeSnapshot(SNAPSHOT)).toBe(
      "3 個時間框架，各自取最新完成的分析；每一列的 as_of 可能不同。",
    );
  });
});

describe("describeStructure", () => {
  test("separates the labels of the latest swing high and swing low", () => {
    expect(describeStructure("HH_HL")).toBe("HH / HL");
  });

  test("has nothing to show until both sides have a label", () => {
    expect(describeStructure(null)).toBeNull();
  });
});

describe("describePremiumDiscount", () => {
  test("names the side and the position inside the dealing range", () => {
    expect(describePremiumDiscount(HOURLY_SUMMARY)).toBe("Premium · 50.4%");
  });

  test("adds a note when the close is inside the ote zone", () => {
    expect(describePremiumDiscount(SNAPSHOT.timeframes["15m"])).toBe("Discount · 20.5% · OTE");
  });

  test("shows a side the frontend has never seen as it is", () => {
    const summary = { premium_discount: "deep_discount", range_position: null, in_ote: null };

    expect(describePremiumDiscount(summary)).toBe("deep_discount");
  });

  test("has nothing to show while there is no dealing range", () => {
    expect(describePremiumDiscount(SNAPSHOT.timeframes["1D"])).toBeNull();
  });
});
