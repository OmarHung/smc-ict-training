// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { IN_SAMPLE_JOB, OUT_OF_SAMPLE_JOB, RULE_JOB } from "@/test/backtestFixtures";
import type { BacktestResultSummary } from "@/types/backtest";

import { StrategySummaryTable } from "./StrategySummaryTable";

const COSTS_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";

const BASELINE = "純規則策略";
const FEW_TRADES = "規則 + setup-outcome-lgbm v4（分數 ≥ 0.4）";
const NO_TRADES = "規則 + setup-outcome-lr v4（分數 ≥ 0.4）";
const EXPECTED_R = "規則 + expected-r-lgbm v4（分數 ≥ 0）";

function renderTable(results: readonly BacktestResultSummary[]) {
  render(<StrategySummaryTable label="策略摘要" results={results} />);
}

function rowOf(label: string): HTMLElement {
  const row = screen.getByText(label).closest("tr");
  if (row === null) {
    throw new Error(`找不到 ${label} 的那一列`);
  }
  return row;
}

function cellsOf(label: string): (string | null)[] {
  return within(rowOf(label))
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

/** 報酬率是第四欄。 */
function returnFigureOf(label: string): Element {
  const figure = within(rowOf(label)).getAllByRole("cell")[3]?.firstElementChild;
  if (figure === null || figure === undefined) {
    throw new Error(`找不到 ${label} 的報酬率`);
  }
  return figure;
}

describe("StrategySummaryTable", () => {
  test("names the table for assistive technology and heads every figure", () => {
    renderTable(RULE_JOB.results);

    const table = within(screen.getByRole("group", { name: "策略摘要" }));
    expect(table.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
      "策略",
      "交易筆數",
      "淨損益",
      "報酬率",
      "最大回撤",
      "勝率",
      "獲利因子",
      "平均 R",
      "Sharpe",
      "結論（只看樣本外）",
    ]);
  });

  test("says right above the figures that trading costs have been deducted", () => {
    renderTable(RULE_JOB.results);

    expect(screen.getByRole("note").textContent).toBe(COSTS_NOTE);
  });

  test("does not claim costs were deducted when one strategy reports they were not", () => {
    const [first, ...rest] = IN_SAMPLE_JOB.results;
    renderTable([{ ...first, costs_included: false }, ...rest]);

    expect(screen.queryByText(COSTS_NOTE)).toBeNull();
    expect(screen.getByRole("note").textContent).toBe(
      "後端回報這份績效沒有扣除交易成本：不能當作績效的預期。",
    );
  });

  test("shows the figures of the baseline and marks it as the baseline instead of judging it", () => {
    renderTable(RULE_JOB.results);

    expect(cellsOf(BASELINE)).toEqual([
      BASELINE,
      "130",
      "-1,591.47",
      "-15.91%",
      "20.83%",
      "35.4%",
      "0.76",
      "-0.20 R",
      "-1.22",
      "基準",
    ]);
  });

  test("lists every strategy of the backtest side by side", () => {
    renderTable(IN_SAMPLE_JOB.results);

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell")[1]?.textContent)).toEqual([
      "55",
      "3",
      "0",
      "183",
    ]);
  });

  test("flags a result that contains in-sample trades right next to its figures", () => {
    renderTable(IN_SAMPLE_JOB.results);

    expect(cellsOf(EXPECTED_R)).toEqual([
      `${EXPECTED_R}含樣本內 135 / 183 筆：績效高估`,
      "183",
      "+23,017.10",
      "+230.17%",
      "14.24%",
      "70.5%",
      "2.53",
      "+0.95 R",
      "7.75",
      "資料不足，不下結論",
    ]);
  });

  test("does not paint an in-sample gain in the colour of a profit", () => {
    renderTable(IN_SAMPLE_JOB.results);

    const figure = returnFigureOf(EXPECTED_R);
    expect(figure.textContent).toBe("+230.17%");
    expect(figure.classList.contains("text-positive-ink")).toBe(false);
    expect(figure.classList.contains("text-warning")).toBe(true);
    expect(rowOf(EXPECTED_R).querySelector(".text-positive-ink")).toBeNull();
  });

  test("keeps the profit colour for a gain made entirely out of sample", () => {
    renderTable(OUT_OF_SAMPLE_JOB.results);

    const figure = returnFigureOf(EXPECTED_R);
    expect(figure.textContent).toBe("+2.22%");
    expect(figure.classList.contains("text-positive-ink")).toBe(true);
    expect(within(rowOf(EXPECTED_R)).queryByText(/含樣本內/)).toBeNull();
  });

  test("marks a gain made on too few trades and does not paint it as a profit", () => {
    const fewTrades = {
      ...RULE_JOB.results[0],
      trade_count: 5,
      is_small_sample: true,
      total_return_pct: 0.1,
      net_profit: 9.77,
    };

    renderTable([fewTrades]);

    const row = rowOf(BASELINE);
    expect(within(row).getByText("只有 5 筆交易：樣本太少")).toBeTruthy();
    expect(returnFigureOf(BASELINE).classList.contains("text-warning")).toBe(true);
    expect(row.querySelector(".text-positive-ink")).toBeNull();
  });

  test("has no small-sample mark for a strategy with enough trades", () => {
    renderTable(RULE_JOB.results);

    expect(RULE_JOB.results[0].is_small_sample).toBe(false);
    expect(within(rowOf(BASELINE)).queryByText(/樣本太少/)).toBeNull();
  });

  test("shows a loss in the colour of a loss", () => {
    renderTable(RULE_JOB.results);

    expect(returnFigureOf(BASELINE).classList.contains("text-negative")).toBe(true);
  });

  test("takes the verdict only from the backend and never reads one into the figures", () => {
    renderTable(OUT_OF_SAMPLE_JOB.results);

    const verdicts = screen
      .getAllByRole("row")
      .slice(1)
      .map((row) => within(row).getAllByRole("cell")[9]?.textContent);
    expect(verdicts).toEqual(["基準", "看不出差別", "看不出差別", "看不出差別"]);
  });

  test("shows a dash, never zero, for what a strategy without trades cannot have", () => {
    renderTable(IN_SAMPLE_JOB.results);

    expect(cellsOf(NO_TRADES)).toEqual([
      `${NO_TRADES}沒有任何交易`,
      "0",
      "0.00",
      "0.00%",
      "0.00%",
      "—",
      "—",
      "—",
      "—",
      "資料不足，不下結論",
    ]);
  });

  test("keeps a real zero win rate apart from a missing one", () => {
    renderTable(IN_SAMPLE_JOB.results);

    const cells = cellsOf(FEW_TRADES);
    expect(cells[0]).toBe(`${FEW_TRADES}含樣本內 3 / 3 筆：績效高估只有 3 筆交易：樣本太少`);
    expect(cells.slice(5, 7)).toEqual(["0.0%", "0.00"]);
  });

  test("says so when a backtest has no strategy to show", () => {
    renderTable([]);

    expect(screen.getByText("這個回測沒有任何策略的結果。")).toBeTruthy();
  });
});
