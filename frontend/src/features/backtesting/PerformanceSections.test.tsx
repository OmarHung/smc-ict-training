// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import {
  FEW_TRADES_RESULT,
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  OUT_OF_SAMPLE_RESULT,
  RULE_RESULT,
} from "@/test/backtestFixtures";
import { backtestMetricsSchema, type BacktestMetrics, type BacktestResult } from "@/types/backtest";

import {
  BeforeCostsSection,
  DrawdownSection,
  HoldingSection,
  OverviewSection,
  RiskRatioSection,
} from "./PerformanceSections";

/** 後端完全沒有附上任何內容的報告：每個欄位都是 null。 */
const EMPTY_METRICS: BacktestMetrics = backtestMetricsSchema.parse({});

const OVERVIEW = "總覽";
const SMALL_SAMPLE = "樣本太少";
const UNAVAILABLE_LIST = "無法計算的指標";
const BEFORE_COSTS_LIST = "未扣成本的數字";

/** 清單裡每一項的名稱、值與說明（沒有說明時是 null）。 */
function readFacts(listName: string): (string | null)[][] {
  const terms = Array.from(screen.getByLabelText(listName).querySelectorAll("dt"));
  return terms.map((term) => {
    const description = term.nextElementSibling;
    return [
      term.textContent,
      description?.children[0]?.textContent ?? null,
      description?.children[1]?.textContent ?? null,
    ];
  });
}

function factOf(listName: string, label: string): (string | null)[] {
  const fact = readFacts(listName).find(([name]) => name === label);
  if (fact === undefined) {
    throw new Error(`「${listName}」裡沒有「${label}」`);
  }
  return fact;
}

/** 某一項的值所在的元素（顏色寫在它的 class 上）。 */
function valueElementOf(listName: string, label: string): Element {
  const term = within(screen.getByLabelText(listName)).getByText(label);
  const value = term.nextElementSibling?.firstElementChild;
  if (value === null || value === undefined) {
    throw new Error(`找不到「${label}」的值`);
  }
  return value;
}

function withMetrics(result: BacktestResult, changes: Partial<BacktestMetrics>): BacktestResult {
  return { ...result, metrics: { ...result.metrics, ...changes } };
}

describe("OverviewSection", () => {
  test("leads with the return and the net profit, then the equity and the trade statistics", () => {
    render(<OverviewSection result={RULE_RESULT} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("總覽 Overview");
    expect(readFacts(OVERVIEW)).toEqual([
      ["總報酬率", "-15.91%", null],
      ["淨損益", "-1,591.47", null],
      ["起始權益", "10,000.00", null],
      ["期末權益", "8,408.53", null],
      ["回測天數", "344 天", null],
      ["交易筆數", "130", "獲利 46 · 虧損 84 · 持平 0"],
      ["勝率", "35.4%", "95% 區間 27.7% ～ 43.9%"],
      ["獲利因子", "0.76", null],
      ["期望值（每筆平均淨損益）", "-12.24", null],
      ["平均 R", "-0.20 R", "95% 區間 -0.49 R ～ +0.11 R"],
      ["總 R", "-26.11 R", null],
      ["平均獲利 R", "+1.87 R", null],
      ["平均虧損 R", "-1.34 R", null],
      ["最佳一筆", "+4.20 R", null],
      ["最差一筆", "-2.20 R", null],
    ]);
  });

  test("shows a loss in the loss colour", () => {
    render(<OverviewSection result={RULE_RESULT} />);

    expect(valueElementOf(OVERVIEW, "總報酬率").className).toContain("text-negative");
    expect(valueElementOf(OVERVIEW, "淨損益").className).toContain("text-negative");
  });

  test("shows an out-of-sample profit in the profit colour", () => {
    render(<OverviewSection result={OUT_OF_SAMPLE_RESULT} />);

    expect(factOf(OVERVIEW, "總報酬率")[1]).toBe("+2.22%");
    expect(valueElementOf(OVERVIEW, "總報酬率").className).toContain("text-positive-ink");
  });

  test("never shows a return that includes in-sample trades in the profit colour", () => {
    render(<OverviewSection result={IN_SAMPLE_RESULT} />);

    const returnFigure = valueElementOf(OVERVIEW, "總報酬率");
    const netProfit = valueElementOf(OVERVIEW, "淨損益");
    expect(returnFigure.textContent).toBe("+230.17%");
    expect(netProfit.textContent).toBe("+23,017.10");
    expect(returnFigure.className).toContain("text-warning");
    expect(netProfit.className).toContain("text-warning");
    expect(returnFigure.className).not.toContain("text-positive-ink");
    expect(netProfit.className).not.toContain("text-positive-ink");
  });

  test("marks a strategy with too few trades and says the statistics are uncertain", () => {
    render(<OverviewSection result={FEW_TRADES_RESULT} />);

    const note = screen.getByText(SMALL_SAMPLE).closest("p");
    expect(note?.textContent).toBe("樣本太少交易不到 30 筆，統計量的不確定性很大。");
  });

  test("does not mark the sample as too small when the backend says it is not", () => {
    render(<OverviewSection result={RULE_RESULT} />);

    expect(screen.queryByText(SMALL_SAMPLE)).toBeNull();
  });

  test("does not mark the sample as too small when the report does not say", () => {
    render(<OverviewSection result={{ ...RULE_RESULT, metrics: EMPTY_METRICS }} />);

    expect(screen.queryByText(SMALL_SAMPLE)).toBeNull();
  });

  test("keeps a real zero win rate and explains the average win that could not be computed", () => {
    render(<OverviewSection result={FEW_TRADES_RESULT} />);

    expect(factOf(OVERVIEW, "勝率")).toEqual(["勝率", "0.0%", "95% 區間 0.0% ～ 56.1%"]);
    expect(factOf(OVERVIEW, "平均獲利 R")).toEqual(["平均獲利 R", "—", "沒有獲利的交易"]);
  });

  test("shows a dash with the backend reason, not a zero win rate, when nothing was traded", () => {
    render(<OverviewSection result={NO_TRADES_RESULT} />);

    expect(factOf(OVERVIEW, "勝率")).toEqual(["勝率", "—", "沒有交易"]);
    expect(factOf(OVERVIEW, "獲利因子")).toEqual(["獲利因子", "—", "沒有交易"]);
    expect(factOf(OVERVIEW, "平均 R")).toEqual(["平均 R", "—", null]);
    expect(screen.queryByText("0.0%")).toBeNull();
  });

  test("has no separate list when every reason already sits next to its value", () => {
    render(<OverviewSection result={FEW_TRADES_RESULT} />);

    expect(screen.queryByRole("list", { name: UNAVAILABLE_LIST })).toBeNull();
  });

  test("lists a metric the overview does not show together with the backend reason", () => {
    const result = withMetrics(FEW_TRADES_RESULT, {
      unavailable: { ...FEW_TRADES_RESULT.metrics.unavailable, recovery_factor: "沒有回撤" },
    });

    render(<OverviewSection result={result} />);

    const items = within(screen.getByRole("list", { name: UNAVAILABLE_LIST })).getAllByRole(
      "listitem",
    );
    expect(items.map((item) => item.textContent)).toEqual(["recovery_factor：沒有回撤"]);
  });

  test("shows dashes for a report with no content", () => {
    render(<OverviewSection result={{ ...RULE_RESULT, metrics: EMPTY_METRICS }} />);

    const facts = readFacts(OVERVIEW).slice(2);
    expect(facts).toHaveLength(13);
    expect(facts.every(([, value, note]) => value === "—" && note === null)).toBe(true);
  });
});

describe("DrawdownSection", () => {
  test("shows the size of the drawdown, when it happened and that it has not been recovered", () => {
    render(<DrawdownSection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("最大回撤 Max Drawdown");
    expect(readFacts("最大回撤")).toEqual([
      ["最大回撤", "20.83%", null],
      ["回撤金額", "2,212.17", null],
      ["高點時間", "2026-02-07 09:15 UTC", null],
      ["谷底時間", "2026-04-12 01:45 UTC", null],
      ["回復時間", "尚未回復", null],
    ]);
  });

  test("shows when equity got back to its previous peak", () => {
    const metrics = {
      ...RULE_RESULT.metrics,
      max_drawdown_recovered_at: "2026-06-01T08:30:00+00:00",
    };

    render(<DrawdownSection metrics={metrics} />);

    expect(factOf("最大回撤", "回復時間")[1]).toBe("2026-06-01 08:30 UTC");
  });

  test("has no recovery to report for a strategy that never had a drawdown", () => {
    render(<DrawdownSection metrics={NO_TRADES_RESULT.metrics} />);

    expect(readFacts("最大回撤")).toEqual([
      ["最大回撤", "0.00%", null],
      ["回撤金額", "0.00", null],
      ["高點時間", "—", null],
      ["谷底時間", "—", null],
      ["回復時間", "—", null],
    ]);
  });
});

describe("RiskRatioSection", () => {
  test("shows the three ratios and says how they are computed", () => {
    render(<RiskRatioSection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(
      "風險調整後的報酬 Risk-adjusted",
    );
    expect(
      screen.getByText(
        "用每日（UTC）權益報酬計算，一年以 365 天年化，無風險利率當作 0。算不出來的比值顯示破折號與原因。",
      ),
    ).toBeTruthy();
    expect(readFacts("風險調整後的報酬")).toEqual([
      ["Sharpe", "-1.22", null],
      ["Sortino", "-1.81", null],
      ["Calmar", "-0.81", null],
    ]);
  });

  test("shows a dash with the reason, never zero, for a ratio that has no value", () => {
    render(<RiskRatioSection metrics={NO_TRADES_RESULT.metrics} />);

    expect(readFacts("風險調整後的報酬")).toEqual([
      ["Sharpe", "—", "每日權益沒有波動，比值沒有定義"],
      ["Sortino", "—", "沒有任何一天是虧損的，比值沒有定義"],
      ["Calmar", "—", "沒有回撤，比值沒有定義"],
    ]);
  });

  test("never leaves the reason blank when the report has no ratios at all", () => {
    render(<RiskRatioSection metrics={EMPTY_METRICS} />);

    expect(readFacts("風險調整後的報酬")).toEqual([
      ["Sharpe", "—", "後端沒有說明原因"],
      ["Sortino", "—", "後端沒有說明原因"],
      ["Calmar", "—", "後端沒有說明原因"],
    ]);
  });
});

describe("HoldingSection", () => {
  test("shows the average and median holding time and the longest streaks", () => {
    render(<HoldingSection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(
      "持有時間與連續勝敗 Holding & Streaks",
    );
    expect(readFacts("持有時間與連續勝敗")).toEqual([
      ["平均持有時間", "4 小時 39 分", null],
      ["持有時間中位數", "30 分", null],
      ["最長連勝", "5 筆", null],
      ["最長連敗", "13 筆", null],
    ]);
  });

  test("has no holding time for a strategy that never traded", () => {
    render(<HoldingSection metrics={NO_TRADES_RESULT.metrics} />);

    expect(readFacts("持有時間與連續勝敗")).toEqual([
      ["平均持有時間", "—", null],
      ["持有時間中位數", "—", null],
      ["最長連勝", "0 筆", null],
      ["最長連敗", "0 筆", null],
    ]);
  });
});

describe("BeforeCostsSection", () => {
  test("labels every figure as before costs and says they are only for comparison", () => {
    render(<BeforeCostsSection metrics={IN_SAMPLE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(
      "未扣成本（對照用）Before Costs",
    );
    expect(
      screen.getByText(
        "下面是只看價格、未扣成本的數字，只用來對照成本吃掉了多少，不是這個策略的績效。",
      ),
    ).toBeTruthy();
    expect(readFacts(BEFORE_COSTS_LIST)).toEqual([
      ["總報酬率（未扣成本）", "+276.84%", null],
      ["價格損益（未扣成本）", "+27,683.68", null],
      ["平均 R（未扣成本）", "+1.11 R", null],
    ]);
  });

  test("keeps the figures muted instead of showing them in the profit colour", () => {
    render(<BeforeCostsSection metrics={IN_SAMPLE_RESULT.metrics} />);

    const labels = ["總報酬率（未扣成本）", "價格損益（未扣成本）", "平均 R（未扣成本）"];
    const classNames = labels.map((label) => valueElementOf(BEFORE_COSTS_LIST, label).className);
    expect(classNames.every((className) => className.includes("text-muted"))).toBe(true);
    expect(classNames.some((className) => className.includes("text-positive-ink"))).toBe(false);
  });

  test("shows dashes for a report with no content", () => {
    render(<BeforeCostsSection metrics={EMPTY_METRICS} />);

    expect(readFacts(BEFORE_COSTS_LIST).map(([, value]) => value)).toEqual(["—", "—", "—"]);
  });
});
