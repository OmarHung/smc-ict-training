import { describe, expect, test } from "vitest";

import { NO_TRADES_RESULT, RULE_RESULT } from "@/test/backtestFixtures";
import { backtestMetricsSchema, type BacktestMetrics } from "@/types/backtest";

import { describeDecision, describeOrderOutcome } from "./backtestLabels";
import {
  listCostRows,
  listCountRows,
  listDirectionRows,
  listMonthlyRows,
} from "./performanceRows";

/** 後端完全沒有附上任何內容的報告：每個欄位都是 null。 */
const EMPTY_METRICS: BacktestMetrics = backtestMetricsSchema.parse({});

describe("listDirectionRows", () => {
  test("lists the long side before the short side with their own statistics", () => {
    const rows = listDirectionRows(RULE_RESULT.metrics);

    expect(rows.map((row) => [row.key, row.label, row.stats?.trades])).toEqual([
      ["long", "做多 Long", 63],
      ["short", "做空 Short", 67],
    ]);
  });

  test("keeps both rows with no statistics when the report has neither side", () => {
    const rows = listDirectionRows(EMPTY_METRICS);

    expect(rows.map((row) => [row.key, row.stats])).toEqual([
      ["long", null],
      ["short", null],
    ]);
  });
});

describe("listMonthlyRows", () => {
  test("keeps the months in the order the backend sent them", () => {
    const rows = listMonthlyRows(RULE_RESULT.metrics);

    expect(rows).toHaveLength(12);
    expect(rows.map((row) => row.month).slice(0, 3)).toEqual(["2026-01", "2026-02", "2026-03"]);
    expect(rows[0]?.trades).toBe(28);
  });

  test("is empty when the report has no monthly returns", () => {
    expect(listMonthlyRows(EMPTY_METRICS)).toEqual([]);
  });
});

describe("listCostRows", () => {
  test("lists fees, slippage and funding and their total with the share of the starting equity", () => {
    const rows = listCostRows(RULE_RESULT.metrics);

    expect(rows.map((row) => [row.key, row.label])).toEqual([
      ["fees", "手續費"],
      ["slippage", "滑價與點差"],
      ["funding", "資金費率"],
      ["total", "合計"],
    ]);
    expect(rows[0]?.amount).toBeCloseTo(1229.7, 1);
    expect(rows[0]?.returnPct).toBeCloseTo(12.3, 1);
    expect(rows[3]?.amount).toBeCloseTo(1571.19, 2);
    expect(rows[3]?.returnPct).toBeCloseTo(15.71, 2);
  });

  test("is empty when the report has no cost breakdown", () => {
    expect(listCostRows(EMPTY_METRICS)).toEqual([]);
  });
});

describe("listCountRows", () => {
  test("orders the decisions from the most frequent to the least and names each one", () => {
    const rows = listCountRows(RULE_RESULT.metrics.decisions, describeDecision);

    expect(rows.slice(0, 3)).toEqual([
      { key: "reject:setup_rules", label: "拒絕 Reject：規則引擎不認為 Setup 成立", count: 3976 },
      {
        key: "wait:risk_limits:max_drawdown",
        label: "等待 Wait：風險限制：回撤達到上限",
        count: 1748,
      },
      {
        key: "wait:risk_limits:consecutive_losses",
        label: "等待 Wait：風險限制：連續虧損後的冷卻期",
        count: 157,
      },
    ]);
    expect(rows).toHaveLength(10);
  });

  test("names the outcome of each entry order", () => {
    const rows = listCountRows(NO_TRADES_RESULT.metrics.orders, describeOrderOutcome);

    expect(rows).toEqual([{ key: "expired", label: "到期沒有成交", count: 1 }]);
  });

  test("keeps the backend order between outcomes that happened equally often", () => {
    const rows = listCountRows({ expired: 2, filled: 5, invalidated: 2 }, (code) => code);

    expect(rows.map((row) => row.key)).toEqual(["filled", "expired", "invalidated"]);
  });

  test("does not change the counts it was given", () => {
    const counts = { expired: 1, filled: 3 };

    listCountRows(counts, (code) => code);

    expect(Object.keys(counts)).toEqual(["expired", "filled"]);
  });

  test("is empty when the report has no such statistics", () => {
    expect(listCountRows(null, describeDecision)).toEqual([]);
  });
});
