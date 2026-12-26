import { describe, expect, test } from "vitest";

import { TIMEFRAMES } from "@/types/market";

import { compareTimeframes, timeframeDurationMs, timeframeRank } from "./timeframes";

describe("timeframeRank", () => {
  test("ranks the supported timeframes from shortest to longest", () => {
    const ranks = ["1m", "5m", "15m", "1H", "4H", "1D"].map(timeframeRank);

    expect(ranks).toEqual([0, 1, 2, 3, 4, 5]);
  });

  test("puts an unknown code after every known timeframe", () => {
    expect(timeframeRank("2W")).toBeGreaterThan(timeframeRank("1D"));
  });
});

describe("compareTimeframes", () => {
  test("sorts the alphabetical order the backend returns into shortest first", () => {
    const sorted = ["15m", "1D", "1H", "4H", "5m"].sort(compareTimeframes);

    expect(sorted).toEqual(["5m", "15m", "1H", "4H", "1D"]);
  });
});

describe("timeframeDurationMs", () => {
  test("gives how long one candle of each supported timeframe lasts", () => {
    const minutes = TIMEFRAMES.map((code) => (timeframeDurationMs(code) ?? 0) / 60_000);

    expect(minutes).toEqual([1, 5, 15, 60, 240, 1_440]);
  });

  test("has no length for a timeframe it does not know", () => {
    expect(timeframeDurationMs("2W")).toBeNull();
  });
});
