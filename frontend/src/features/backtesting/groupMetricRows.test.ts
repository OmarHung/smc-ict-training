import { describe, expect, test } from "vitest";

import { BACKTEST_OPTIONS, GROUP_METRICS } from "@/test/backtestFixtures";

import {
  defaultDimension,
  groupCost,
  hasSmallSample,
  listDimensions,
  resolveDimension,
  selectGroups,
  SMALL_SAMPLE_TRADES,
} from "./groupMetricRows";

describe("listDimensions", () => {
  test("uses the dimensions and the order the backend options give", () => {
    expect(listDimensions(BACKTEST_OPTIONS.dimensions, GROUP_METRICS)).toEqual([
      "overall",
      "direction",
      "symbol",
      "definition",
      "session",
      "trend",
      "volatility",
      "month",
      "exit_reason",
    ]);
  });

  test("falls back to the dimensions found in the response, in the order they appear", () => {
    expect(listDimensions(null, GROUP_METRICS)).toEqual([
      "definition",
      "direction",
      "exit_reason",
      "month",
      "overall",
      "session",
      "symbol",
      "trend",
      "volatility",
    ]);
  });

  test("has nothing to offer while neither the options nor the response are known", () => {
    expect(listDimensions(null, [])).toEqual([]);
  });
});

describe("defaultDimension", () => {
  test("starts on the first breakdown rather than on the overall row", () => {
    expect(defaultDimension(BACKTEST_OPTIONS.dimensions)).toBe("direction");
  });

  test("shows the overall row when it is the only dimension", () => {
    expect(defaultDimension(["overall"])).toBe("overall");
  });

  test("is nothing when there is no dimension at all", () => {
    expect(defaultDimension([])).toBeNull();
  });
});

describe("resolveDimension", () => {
  test("keeps the dimension the user picked", () => {
    expect(resolveDimension("session", BACKTEST_OPTIONS.dimensions)).toBe("session");
  });

  test("uses the default until the user picks one", () => {
    expect(resolveDimension(null, BACKTEST_OPTIONS.dimensions)).toBe("direction");
  });

  test("goes back to the default when the picked dimension is no longer offered", () => {
    expect(resolveDimension("session", ["overall", "symbol"])).toBe("symbol");
  });
});

describe("selectGroups", () => {
  test("returns the groups of one dimension in the order the backend sent them", () => {
    const keys = selectGroups(GROUP_METRICS, "exit_reason").map((group) => group.key);

    expect(keys).toEqual(["stop_loss", "take_profit", "time_limit"]);
  });

  test("returns nothing for a dimension without groups or when none is selected", () => {
    expect(selectGroups(GROUP_METRICS, "weekday")).toEqual([]);
    expect(selectGroups(GROUP_METRICS, null)).toEqual([]);
  });
});

describe("groupCost", () => {
  test("adds fees, slippage and funding", () => {
    const [overall] = selectGroups(GROUP_METRICS, "overall");

    expect(groupCost(overall)).toBeCloseTo(1571.19, 2);
  });
});

describe("hasSmallSample", () => {
  test("is true when any group has too few trades", () => {
    expect(hasSmallSample(selectGroups(GROUP_METRICS, "exit_reason"))).toBe(true);
  });

  test("is false when every group has enough trades", () => {
    expect(hasSmallSample(selectGroups(GROUP_METRICS, "direction"))).toBe(false);
  });

  test("agrees with the threshold the caption names", () => {
    const small = GROUP_METRICS.filter((group) => group.is_small_sample);
    const large = GROUP_METRICS.filter((group) => !group.is_small_sample);

    expect(small.every((group) => group.trades < SMALL_SAMPLE_TRADES)).toBe(true);
    expect(large.every((group) => group.trades >= SMALL_SAMPLE_TRADES)).toBe(true);
  });
});
