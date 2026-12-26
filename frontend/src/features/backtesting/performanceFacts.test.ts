import { describe, expect, test } from "vitest";

import { EMPTY_VALUE } from "@/lib/format";
import {
  FEW_TRADES_RESULT,
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  RULE_RESULT,
} from "@/test/backtestFixtures";
import { backtestMetricsSchema, type BacktestMetrics } from "@/types/backtest";

import {
  listActivityFacts,
  listBeforeCostFacts,
  listCostFacts,
  listDrawdownFacts,
  listHoldingFacts,
  listOtherUnavailable,
  listOverviewFacts,
  listRatioFacts,
  NO_REASON_GIVEN,
  NOT_RECOVERED,
  type PerformanceFact,
} from "./performanceFacts";

/** 後端完全沒有附上任何內容的報告：每個欄位都是 null。 */
const EMPTY_METRICS: BacktestMetrics = backtestMetricsSchema.parse({});

function factOf(facts: readonly PerformanceFact[], label: string): PerformanceFact {
  const fact = facts.find((candidate) => candidate.label === label);
  if (fact === undefined) {
    throw new Error(`清單裡沒有「${label}」`);
  }
  return fact;
}

function valuesOf(facts: readonly PerformanceFact[]): string[] {
  return facts.map((fact) => fact.value);
}

describe("listOverviewFacts", () => {
  test("lists the equity, the trade counts and the per-trade statistics of the baseline", () => {
    const facts = listOverviewFacts(RULE_RESULT.metrics);

    expect(facts.map(({ label, value }) => [label, value])).toEqual([
      ["起始權益", "10,000.00"],
      ["期末權益", "8,408.53"],
      ["回測天數", "344 天"],
      ["交易筆數", "130"],
      ["勝率", "35.4%"],
      ["獲利因子", "0.76"],
      ["期望值（每筆平均淨損益）", "-12.24"],
      ["平均 R", "-0.20 R"],
      ["總 R", "-26.11 R"],
      ["平均獲利 R", "+1.87 R"],
      ["平均虧損 R", "-1.34 R"],
      ["最佳一筆", "+4.20 R"],
      ["最差一筆", "-2.20 R"],
    ]);
  });

  test("breaks the trade count down into wins, losses and breakeven trades", () => {
    const facts = listOverviewFacts(RULE_RESULT.metrics);

    expect(factOf(facts, "交易筆數").note).toBe("獲利 46 · 虧損 84 · 持平 0");
  });

  test("puts the 95% interval next to the win rate and the average r", () => {
    const facts = listOverviewFacts(RULE_RESULT.metrics);

    expect(factOf(facts, "勝率").note).toBe("95% 區間 27.7% ～ 43.9%");
    expect(factOf(facts, "平均 R").note).toBe("95% 區間 -0.49 R ～ +0.11 R");
  });

  test("shows a dash with the backend reason, never zero, when nothing was traded", () => {
    const facts = listOverviewFacts(NO_TRADES_RESULT.metrics);

    expect(factOf(facts, "勝率")).toEqual({ label: "勝率", value: EMPTY_VALUE, note: "沒有交易" });
    expect(factOf(facts, "獲利因子")).toMatchObject({ value: EMPTY_VALUE, note: "沒有交易" });
    expect(factOf(facts, "平均 R")).toMatchObject({ value: EMPTY_VALUE, note: null });
    expect(factOf(facts, "最佳一筆").value).toBe(EMPTY_VALUE);
  });

  test("keeps a real zero win rate as zero and explains the average win that has no trades", () => {
    const facts = listOverviewFacts(FEW_TRADES_RESULT.metrics);

    expect(factOf(facts, "勝率")).toMatchObject({ value: "0.0%", note: "95% 區間 0.0% ～ 56.1%" });
    expect(factOf(facts, "平均獲利 R")).toMatchObject({
      value: EMPTY_VALUE,
      note: "沒有獲利的交易",
    });
  });

  test("joins the interval and the backend reason when a metric has both", () => {
    const metrics: BacktestMetrics = {
      ...RULE_RESULT.metrics,
      unavailable: { win_rate: "只有估計值" },
    };

    expect(factOf(listOverviewFacts(metrics), "勝率").note).toBe(
      "95% 區間 27.7% ～ 43.9%；只有估計值",
    );
  });

  test("shows only dashes, without units or notes, for a report with no content", () => {
    const facts = listOverviewFacts(EMPTY_METRICS);

    expect(new Set(valuesOf(facts))).toEqual(new Set([EMPTY_VALUE]));
    expect(facts.every((fact) => fact.note === null)).toBe(true);
  });

  test("shows a dash for each outcome count the report left out", () => {
    const metrics: BacktestMetrics = { ...EMPTY_METRICS, trades: 3, losses: 3 };

    expect(factOf(listOverviewFacts(metrics), "交易筆數").note).toBe("獲利 — · 虧損 3 · 持平 —");
  });
});

describe("listOtherUnavailable", () => {
  test("is empty when every unavailable metric already sits next to its value", () => {
    expect(listOtherUnavailable(NO_TRADES_RESULT.metrics)).toEqual([]);
    expect(listOtherUnavailable(EMPTY_METRICS)).toEqual([]);
  });

  test("lists a metric the overview does not show together with its reason", () => {
    const metrics: BacktestMetrics = {
      ...RULE_RESULT.metrics,
      unavailable: { profit_factor: "沒有虧損的交易", ulcer_index: "回測不到 30 天" },
    };

    expect(listOtherUnavailable(metrics)).toEqual([
      { metric: "ulcer_index", reason: "回測不到 30 天" },
    ]);
  });
});

describe("listDrawdownFacts", () => {
  test("says the drawdown has not been recovered while equity is still below its peak", () => {
    const facts = listDrawdownFacts(RULE_RESULT.metrics);

    expect(facts.map(({ label, value }) => [label, value])).toEqual([
      ["最大回撤", "20.83%"],
      ["回撤金額", "2,212.17"],
      ["高點時間", "2026-02-07 09:15 UTC"],
      ["谷底時間", "2026-04-12 01:45 UTC"],
      ["回復時間", NOT_RECOVERED],
    ]);
  });

  test("shows when equity got back to its previous peak", () => {
    const metrics: BacktestMetrics = {
      ...RULE_RESULT.metrics,
      max_drawdown_recovered_at: "2026-06-01T08:00:00+00:00",
    };

    expect(factOf(listDrawdownFacts(metrics), "回復時間").value).toBe("2026-06-01 08:00 UTC");
  });

  test("has no recovery to report when there was no drawdown at all", () => {
    const facts = listDrawdownFacts(NO_TRADES_RESULT.metrics);

    expect(valuesOf(facts)).toEqual(["0.00%", "0.00", EMPTY_VALUE, EMPTY_VALUE, EMPTY_VALUE]);
  });
});

describe("listRatioFacts", () => {
  test("shows the three ratios without a note when they could be computed", () => {
    expect(listRatioFacts(IN_SAMPLE_RESULT.metrics)).toEqual([
      { label: "Sharpe", value: "7.75", note: null },
      { label: "Sortino", value: "22.90", note: null },
      { label: "Calmar", value: "28.70", note: null },
    ]);
  });

  test("shows a dash with the backend reason for each ratio that has no value", () => {
    expect(listRatioFacts(NO_TRADES_RESULT.metrics)).toEqual([
      { label: "Sharpe", value: EMPTY_VALUE, note: "每日權益沒有波動，比值沒有定義" },
      { label: "Sortino", value: EMPTY_VALUE, note: "沒有任何一天是虧損的，比值沒有定義" },
      { label: "Calmar", value: EMPTY_VALUE, note: "沒有回撤，比值沒有定義" },
    ]);
  });

  test("falls back to the reason listed under unavailable metrics", () => {
    const metrics: BacktestMetrics = {
      ...EMPTY_METRICS,
      sharpe: { value: null, reason: null },
      unavailable: { sharpe: "回測不到 30 天", sortino: "回測不到 30 天" },
    };

    const [sharpe, sortino] = listRatioFacts(metrics);

    expect(sharpe).toEqual({ label: "Sharpe", value: EMPTY_VALUE, note: "回測不到 30 天" });
    expect(sortino).toEqual({ label: "Sortino", value: EMPTY_VALUE, note: "回測不到 30 天" });
  });

  test("says the backend gave no reason instead of leaving the note blank", () => {
    const facts = listRatioFacts(EMPTY_METRICS);

    expect(facts.map((fact) => [fact.value, fact.note])).toEqual([
      [EMPTY_VALUE, NO_REASON_GIVEN],
      [EMPTY_VALUE, NO_REASON_GIVEN],
      [EMPTY_VALUE, NO_REASON_GIVEN],
    ]);
  });
});

describe("listHoldingFacts", () => {
  test("shows the average and median holding time and the longest streaks", () => {
    expect(listHoldingFacts(RULE_RESULT.metrics).map(({ label, value }) => [label, value])).toEqual([
      ["平均持有時間", "4 小時 39 分"],
      ["持有時間中位數", "30 分"],
      ["最長連勝", "5 筆"],
      ["最長連敗", "13 筆"],
    ]);
  });

  test("has no holding time for a strategy that never traded", () => {
    const facts = listHoldingFacts(NO_TRADES_RESULT.metrics);

    expect(valuesOf(facts)).toEqual([EMPTY_VALUE, EMPTY_VALUE, "0 筆", "0 筆"]);
  });
});

describe("listCostFacts", () => {
  test("shows how many r each trade lost to costs and their share of the gross profit", () => {
    expect(listCostFacts(IN_SAMPLE_RESULT.metrics)).toEqual([
      { label: "平均每筆交易的成本", value: "0.16 R", note: null },
      { label: "成本占獲利（未扣成本）的比例", value: "16.86%", note: null },
    ]);
  });

  test("explains that the share has no meaning when the gross result is not a profit", () => {
    const [averageCost, share] = listCostFacts(RULE_RESULT.metrics);

    expect(averageCost.value).toBe("0.27 R");
    expect(share).toMatchObject({
      value: EMPTY_VALUE,
      note: "未扣成本的損益不是正的，沒有這個比例",
    });
  });

  test("shows dashes without a made-up reason when the report has no cost breakdown", () => {
    expect(listCostFacts(EMPTY_METRICS).map((fact) => [fact.value, fact.note])).toEqual([
      [EMPTY_VALUE, null],
      [EMPTY_VALUE, null],
    ]);
  });
});

describe("listBeforeCostFacts", () => {
  test("labels every figure that has no costs deducted", () => {
    expect(listBeforeCostFacts(IN_SAMPLE_RESULT.metrics)).toEqual([
      { label: "總報酬率（未扣成本）", value: "+276.84%", note: null },
      { label: "價格損益（未扣成本）", value: "+27,683.68", note: null },
      { label: "平均 R（未扣成本）", value: "+1.11 R", note: null },
    ]);
  });

  test("shows dashes for a report with no content", () => {
    expect(valuesOf(listBeforeCostFacts(EMPTY_METRICS))).toEqual([
      EMPTY_VALUE,
      EMPTY_VALUE,
      EMPTY_VALUE,
    ]);
  });
});

describe("listActivityFacts", () => {
  test("shows the signals, the settlements, the forced exits and when trading stopped", () => {
    expect(listActivityFacts(RULE_RESULT.metrics).map(({ label, value }) => [label, value])).toEqual([
      ["送進決策引擎的 Setup", "6,352 個"],
      ["資金費率結算", "0 次"],
      ["回測結束時強制平倉", "0 筆"],
      ["風險限制讓策略停止開新倉的時間", "2026-04-12 01:40 UTC"],
      ["帳戶權益歸零的時間", EMPTY_VALUE],
      ["停損移動（保本、移動停損）", EMPTY_VALUE],
    ]);
  });

  test("shows how often the stop moved and how often that bar also traded at the new stop", () => {
    const metrics: BacktestMetrics = {
      ...RULE_RESULT.metrics,
      stop_moves: 12,
      stop_moves_retraced: 5,
    };

    expect(listActivityFacts(metrics)[5]).toEqual({
      label: "停損移動（保本、移動停損）",
      value: "12 次",
      note: "其中 5 次，那一根 K 線的價格也到過新的停損價：停損是每根收盤才更新的，即時移動的停損會在那一根出場",
    });
  });

  test("adds no note when no stop move was retraced within its bar", () => {
    const metrics: BacktestMetrics = { ...RULE_RESULT.metrics, stop_moves: 3, stop_moves_retraced: 0 };

    expect(listActivityFacts(metrics)[5]).toEqual({
      label: "停損移動（保本、移動停損）",
      value: "3 次",
      note: null,
    });
  });

  test("shows when the account was wiped out", () => {
    const metrics: BacktestMetrics = {
      ...RULE_RESULT.metrics,
      depleted_at: "2026-03-02T10:05:00+00:00",
    };

    expect(listActivityFacts(metrics)[4]?.value).toBe("2026-03-02 10:05 UTC");
  });
});
