import { describe, expect, test } from "vitest";

import { EQUITY_POINTS } from "@/test/backtestFixtures";
import type { EquityPoint } from "@/types/backtest";

import {
  hasEnoughPoints,
  listEquityFacts,
  MIN_CHART_POINTS,
  summarizeEquity,
  toChartTime,
  toEquitySeriesData,
} from "./equityChartData";

const SECONDS_PER_DAY = 86_400;
const JAN_15 = Date.UTC(2026, 0, 15) / 1000;
const DEC_25 = Date.UTC(2026, 11, 25) / 1000;

function pointAt(time: string, overrides: Partial<EquityPoint> = {}): EquityPoint {
  return { time, balance: 10_000, equity: 10_000, equity_low: 10_000, drawdown_pct: 0, ...overrides };
}

describe("toChartTime", () => {
  test("turns an iso time into utc seconds", () => {
    expect(toChartTime("2026-01-15T00:00:00Z")).toBe(JAN_15);
  });

  test("reads a time with an offset as the same instant", () => {
    expect(toChartTime("2026-01-15T08:00:00+08:00")).toBe(JAN_15);
  });

  test("drops the fraction of a second", () => {
    expect(toChartTime("2026-01-15T00:00:00.999Z")).toBe(JAN_15);
  });

  test("has no time for a value that is not a date", () => {
    expect(toChartTime("not a time")).toBeNull();
  });
});

describe("toEquitySeriesData", () => {
  test("plots the equity and the lowest equity of every period the backend sent", () => {
    const data = toEquitySeriesData(EQUITY_POINTS);

    expect(data.equity).toHaveLength(EQUITY_POINTS.length);
    expect(data.equity[0]).toEqual({ time: JAN_15, value: 10_000 });
    expect(data.equity[1]).toEqual({ time: JAN_15 + SECONDS_PER_DAY, value: 10148.695284103998 });
    expect(data.equityLow[1]).toEqual({
      time: JAN_15 + SECONDS_PER_DAY,
      value: 9883.240162439999,
    });
    expect(data.equity.at(-1)).toEqual({ time: DEC_25, value: 8408.531479634881 });
  });

  test("hangs the drawdown below zero as a negative percentage", () => {
    const { drawdown } = toEquitySeriesData(EQUITY_POINTS);

    expect(drawdown[1]).toEqual({ time: JAN_15 + SECONDS_PER_DAY, value: -2.256545639347034 });
    expect(drawdown.at(-1)?.value).toBe(-20.828818388830133);
    expect(drawdown.every((point) => point.value <= 0)).toBe(true);
  });

  test("plots no drawdown as zero rather than negative zero", () => {
    const { drawdown } = toEquitySeriesData(EQUITY_POINTS);

    expect(Object.is(drawdown[0]?.value, 0)).toBe(true);
  });

  test("puts points that arrive out of order back in time order", () => {
    const reversed = [...EQUITY_POINTS].reverse();

    expect(toEquitySeriesData(reversed)).toEqual(toEquitySeriesData(EQUITY_POINTS));
  });

  test("keeps every time strictly ascending", () => {
    const shuffled = [EQUITY_POINTS[3], EQUITY_POINTS[0], EQUITY_POINTS[5], EQUITY_POINTS[1]].filter(
      (point) => point !== undefined,
    );

    const times = toEquitySeriesData(shuffled).equity.map((point) => point.time);

    expect(times).toEqual([...times].sort((a, b) => a - b));
    expect(new Set(times).size).toBe(times.length);
  });

  test("merges two points at the same time without hiding the worst of either", () => {
    const earlier = pointAt("2026-01-16T00:00:00Z", {
      equity: 9_900,
      equity_low: 9_700,
      drawdown_pct: 3,
    });
    const later = pointAt("2026-01-16T00:00:00Z", {
      equity: 9_950,
      equity_low: 9_800,
      drawdown_pct: 2,
    });

    const data = toEquitySeriesData([pointAt("2026-01-15T00:00:00Z"), earlier, later]);

    expect(data.equity).toHaveLength(2);
    expect(data.equity[1]?.value).toBe(9_950);
    expect(data.equityLow[1]?.value).toBe(9_700);
    expect(data.drawdown[1]?.value).toBe(-3);
  });

  test("leaves out a point whose time cannot be read", () => {
    const data = toEquitySeriesData([
      pointAt("2026-01-15T00:00:00Z"),
      pointAt("yesterday", { equity: 1 }),
      pointAt("2026-01-16T00:00:00Z"),
    ]);

    expect(data.equity.map((point) => point.value)).toEqual([10_000, 10_000]);
    expect(data.equityLow).toHaveLength(2);
    expect(data.drawdown).toHaveLength(2);
  });

  test("does not reorder the points it was given", () => {
    const reversed = [...EQUITY_POINTS].reverse();
    const before = [...reversed];

    toEquitySeriesData(reversed);

    expect(reversed).toEqual(before);
  });

  test("has nothing to plot when the backend sent no points", () => {
    expect(toEquitySeriesData([])).toEqual({ equity: [], equityLow: [], drawdown: [] });
  });
});

describe("hasEnoughPoints", () => {
  test("needs two points to draw a line", () => {
    expect(MIN_CHART_POINTS).toBe(2);
    expect(hasEnoughPoints(toEquitySeriesData(EQUITY_POINTS.slice(0, 2)))).toBe(true);
  });

  test.each([
    ["no points", 0],
    ["a single point", 1],
  ])("is false with %s", (_label, count) => {
    expect(hasEnoughPoints(toEquitySeriesData(EQUITY_POINTS.slice(0, count)))).toBe(false);
  });
});

describe("summarizeEquity", () => {
  test("reports where the curve starts and ends and its worst moments", () => {
    expect(summarizeEquity(EQUITY_POINTS)).toEqual({
      firstTime: "2026-01-15T00:00:00Z",
      lastTime: "2026-12-25T00:00:00Z",
      startEquity: 10_000,
      endEquity: 8408.531479634881,
      lowestEquity: 8408.531479634881,
      deepestDrawdownPct: 20.828818388830133,
      pointCount: 7,
    });
  });

  test("takes the lowest equity from inside the periods, not from their closing values", () => {
    const summary = summarizeEquity([
      pointAt("2026-01-15T00:00:00Z"),
      pointAt("2026-01-16T00:00:00Z", { equity: 10_100, equity_low: 9_400, drawdown_pct: 6 }),
      pointAt("2026-01-17T00:00:00Z", { equity: 10_200, equity_low: 10_050, drawdown_pct: 1 }),
    ]);

    expect(summary?.lowestEquity).toBe(9_400);
    expect(summary?.deepestDrawdownPct).toBe(6);
    expect(summary?.endEquity).toBe(10_200);
  });

  test("starts from the earliest point even when the points arrive out of order", () => {
    const summary = summarizeEquity([...EQUITY_POINTS].reverse());

    expect(summary?.firstTime).toBe("2026-01-15T00:00:00Z");
    expect(summary?.startEquity).toBe(10_000);
  });

  test.each([
    ["the backend sent no points", []],
    ["no point has a readable time", [pointAt("not a time")]],
  ])("has no summary when %s", (_label, points) => {
    expect(summarizeEquity(points)).toBeNull();
  });
});

describe("listEquityFacts", () => {
  test("words the summary with the units the rest of the report uses", () => {
    const summary = summarizeEquity(EQUITY_POINTS);
    if (summary === null) {
      throw new Error("樣本的權益曲線應該要有摘要");
    }

    expect(listEquityFacts(summary)).toEqual([
      { label: "期初權益", value: "10,000.00" },
      { label: "期末權益", value: "8,408.53" },
      { label: "最低權益", value: "8,408.53" },
      { label: "最深回撤", value: "20.83%" },
      { label: "第一個時間點", value: "2026-01-15 00:00 UTC" },
      { label: "最後一個時間點", value: "2026-12-25 00:00 UTC" },
      { label: "資料點數", value: "7" },
    ]);
  });
});
