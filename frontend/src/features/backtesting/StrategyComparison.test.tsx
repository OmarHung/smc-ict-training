// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import {
  IN_SAMPLE_DETAIL,
  IN_SAMPLE_RESULT,
  OUT_OF_SAMPLE_DETAIL,
  OUT_OF_SAMPLE_RESULT,
  RULE_DETAIL,
  RULE_RESULT,
} from "@/test/backtestFixtures";
import type { BacktestResult } from "@/types/backtest";

import { StrategyComparison } from "./StrategyComparison";

const PERFORMANCE = "各策略的績效";
const COMPARISON = "AI 過濾與基準的比較";

const COSTS_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";
const COSTS_MISSING_NOTE = "後端回報這份績效沒有扣除交易成本：不能當作績效的預期。";
const NO_AI_STRATEGY = "這個回測只有純規則策略，沒有 AI 策略可以和基準比較。";

const BASELINE = "純規則策略";
const FEW_TRADES = "規則 + setup-outcome-lgbm v4（分數 ≥ 0.4）";
const NO_TRADES = "規則 + setup-outcome-lr v4（分數 ≥ 0.4）";
const EXPECTED_R = "規則 + expected-r-lgbm v4（分數 ≥ 0）";
const IN_SAMPLE_MARK = "含樣本內 135 / 183 筆：績效高估";

function renderComparison(results: readonly BacktestResult[]) {
  return render(<StrategyComparison results={results} />);
}

function tableOf(name: string) {
  return within(screen.getByRole("group", { name }));
}

function headersOf(name: string): (string | null)[] {
  return tableOf(name)
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

/** 某個表格裡，某個策略的那一列（主列，不含它下面的提醒）。 */
function rowOf(table: string, label: string): HTMLElement {
  const row = tableOf(table).getByText(label).closest("tr");
  if (row === null) {
    throw new Error(`「${table}」裡找不到 ${label} 的那一列`);
  }
  return row;
}

function cellsOf(table: string, label: string): (string | null)[] {
  return within(rowOf(table, label))
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

/** 績效表格裡某一欄的數字：淨損益是第三欄，報酬率是第四欄。 */
function figureOf(label: string, columnIndex: number): Element {
  const figure = within(rowOf(PERFORMANCE, label)).getAllByRole("cell")[columnIndex]
    ?.firstElementChild;
  if (figure === null || figure === undefined) {
    throw new Error(`找不到 ${label} 第 ${columnIndex + 1} 欄的數字`);
  }
  return figure;
}

const NET_PROFIT_COLUMN = 2;
const RETURN_COLUMN = 3;

describe("StrategyComparison", () => {
  test("says right above the figures that trading costs have been deducted", () => {
    renderComparison(IN_SAMPLE_DETAIL.results);

    expect(screen.getByRole("region", { name: "策略比較 Comparison" })).toBeTruthy();
    expect(screen.getByText(COSTS_NOTE).getAttribute("role")).toBe("note");
    expect(screen.queryByText(COSTS_MISSING_NOTE)).toBeNull();
  });

  test("does not claim costs were deducted when one strategy reports they were not", () => {
    const results = IN_SAMPLE_DETAIL.results.map((result) =>
      result.variant === IN_SAMPLE_RESULT.variant ? { ...result, costs_included: false } : result,
    );

    renderComparison(results);

    expect(screen.getByText(COSTS_MISSING_NOTE)).toBeTruthy();
    expect(screen.queryByText(COSTS_NOTE)).toBeNull();
  });

  test("puts every strategy side by side under the same figures", () => {
    renderComparison(IN_SAMPLE_DETAIL.results);

    expect(headersOf(PERFORMANCE)).toEqual([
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
    expect(cellsOf(PERFORMANCE, BASELINE).slice(0, 5)).toEqual([
      BASELINE,
      "55",
      "-1,806.85",
      "-18.07%",
      "20.36%",
    ]);
    expect(cellsOf(PERFORMANCE, BASELINE).at(-1)).toBe("基準");
    expect(cellsOf(PERFORMANCE, FEW_TRADES).slice(1, 4)).toEqual(["3", "-264.55", "-2.65%"]);
    expect(cellsOf(PERFORMANCE, NO_TRADES)[0]).toBe(`${NO_TRADES}沒有任何交易`);
  });

  test("lists each strategy's own warnings in full, right under its figures", () => {
    renderComparison(IN_SAMPLE_DETAIL.results);

    for (const result of IN_SAMPLE_DETAIL.results) {
      const note = screen.getByRole("note", { name: `${result.label} 的提醒` });
      expect(within(note).getAllByRole("listitem").map((item) => item.textContent)).toEqual(
        result.metrics.warnings,
      );
      expect(rowOf(PERFORMANCE, result.label).nextElementSibling?.contains(note)).toBe(true);
    }
    expect(IN_SAMPLE_DETAIL.results.map((result) => result.metrics.warnings?.length)).toEqual([
      1, 5, 5, 4,
    ]);
    expect(screen.queryByRole("button")).toBeNull();
  });

  test("shows the drawdown-limit warning next to the rule-only strategy it belongs to", () => {
    renderComparison(RULE_DETAIL.results);

    const note = within(screen.getByRole("note", { name: `${BASELINE} 的提醒` }));
    expect(
      note.getByText("最大回撤限制在 2026-04-12T01:40:00+00:00 觸發，之後沒有再開新倉。"),
    ).toBeTruthy();
  });

  test("adds no warning row for a strategy the backend raised no warning about", () => {
    const unreported: BacktestResult = {
      ...RULE_RESULT,
      metrics: { ...RULE_RESULT.metrics, warnings: null },
    };
    const clean: BacktestResult = {
      ...OUT_OF_SAMPLE_RESULT,
      metrics: { ...OUT_OF_SAMPLE_RESULT.metrics, warnings: [] },
    };

    renderComparison([unreported, clean]);

    expect(screen.getAllByRole("note").map((note) => note.textContent)).toEqual([COSTS_NOTE]);
    expect(tableOf(PERFORMANCE).getAllByRole("row")).toHaveLength(3);
  });

  test("marks the +230% strategy as including in-sample trades and never colours it as a profit", () => {
    renderComparison(IN_SAMPLE_DETAIL.results);

    expect(cellsOf(PERFORMANCE, EXPECTED_R).slice(0, 5)).toEqual([
      `${EXPECTED_R}${IN_SAMPLE_MARK}`,
      "183",
      "+23,017.10",
      "+230.17%",
      "14.24%",
    ]);
    for (const column of [NET_PROFIT_COLUMN, RETURN_COLUMN]) {
      const figure = figureOf(EXPECTED_R, column);
      expect(figure.className).not.toContain("text-positive-ink");
      expect(figure.className).toContain("text-warning");
    }
    expect(cellsOf(PERFORMANCE, EXPECTED_R).at(-1)).toBe("資料不足，不下結論");
  });

  test("gives no verdict on the in-sample strategy: no lift, no overall verdict", () => {
    renderComparison(IN_SAMPLE_DETAIL.results);

    expect(headersOf(COMPARISON)).toEqual([
      "策略",
      "結論（只看樣本外）",
      "樣本外的挑選提升（95% 區間）",
      "樣本外：模型的挑選",
      "整段：模型的挑選",
      "整段的結論",
      "樣本內 / 全部筆數",
      "模型看過的期間",
    ]);
    expect(cellsOf(COMPARISON, EXPECTED_R)).toEqual([
      `${EXPECTED_R}${IN_SAMPLE_MARK}`,
      "資料不足，不下結論",
      "—",
      "留下 0 / 濾掉 0 / 新增 48",
      "留下 10 / 濾掉 45 / 新增 173",
      "包含樣本內，不下結論",
      "135 / 183",
      "2026-10-28 14:50 UTC 之前",
    ]);
    // 整段（含樣本內）的挑選提升 +2.15 R 不可以出現在畫面上。
    expect(screen.queryByText(/2\.15 R/)).toBeNull();
  });

  test("compares only the ai strategies with the baseline, one row each", () => {
    renderComparison(IN_SAMPLE_DETAIL.results);

    const rows = tableOf(COMPARISON).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell")[0]?.textContent)).toEqual([
      `${FEW_TRADES}含樣本內 3 / 3 筆：績效高估`,
      NO_TRADES,
      `${EXPECTED_R}${IN_SAMPLE_MARK}`,
    ]);
  });

  test("shows the out-of-sample comparison: inconclusive, with the lift interval and what the model kept, removed and added", () => {
    renderComparison(OUT_OF_SAMPLE_DETAIL.results);

    expect(cellsOf(COMPARISON, EXPECTED_R)).toEqual([
      EXPECTED_R,
      "看不出差別",
      "+0.08 R（-0.50 R ～ +0.67 R）",
      "留下 24 / 濾掉 82 / 新增 19",
      "留下 24 / 濾掉 82 / 新增 19",
      "看不出差別",
      "0 / 43",
      "2026-10-28 14:50 UTC 之前",
    ]);
    expect(cellsOf(PERFORMANCE, EXPECTED_R).at(-1)).toBe("看不出差別");
  });

  test("colours a profit made entirely out of sample as a profit", () => {
    renderComparison(OUT_OF_SAMPLE_DETAIL.results);

    const figure = figureOf(EXPECTED_R, RETURN_COLUMN);
    expect(figure.textContent).toBe("+2.22%");
    expect(figure.className).toContain("text-positive-ink");
    expect(figureOf(BASELINE, RETURN_COLUMN).className).toContain("text-negative");
  });

  test("explains selection lift and that tuning on the same data is not evidence", () => {
    renderComparison(OUT_OF_SAMPLE_DETAIL.results);

    expect(screen.getByRole("heading", { name: COMPARISON })).toBeTruthy();
    expect(screen.getByText(/^挑選的提升（selection lift）：在純規則策略的交易裡/)).toBeTruthy();
    expect(screen.getByText(/區間跨過 0 就看不出模型的挑選有沒有用。$/)).toBeTruthy();
    expect(screen.getByText(/^結論只根據樣本外的期間/)).toBeTruthy();
    expect(screen.getByText(/在同一段資料上反覆嘗試到好看為止，不是證據。$/)).toBeTruthy();
  });

  test("explains the backward test only when a comparison counts the earlier period as unseen", () => {
    const comparison = OUT_OF_SAMPLE_RESULT.comparison;
    const withStart = OUT_OF_SAMPLE_DETAIL.results.map((result) =>
      result.variant === OUT_OF_SAMPLE_RESULT.variant && comparison !== null
        ? { ...result, comparison: { ...comparison, in_sample_from: "2026-03-31T00:00:00+00:00" } }
        : result,
    );
    const note = /^樣本外有兩段：模型的測試段開始之後成立的 Setup.*往回測/;

    const { unmount } = renderComparison(withStart);
    expect(screen.getByText(note)).toBeTruthy();
    unmount();

    // 沒有記錄開頭的結果，把訓練資料之前的交易算成樣本內：不能說那一段是樣本外
    renderComparison(OUT_OF_SAMPLE_DETAIL.results);
    expect(screen.queryByText(note)).toBeNull();
  });

  test("explains what kept, removed and added count, and that they do not add up to the strategy's trades", () => {
    renderComparison(OUT_OF_SAMPLE_DETAIL.results);

    expect(screen.getByText(/^模型的挑選：「留下」與「濾掉」是純規則策略的交易裡/)).toBeTruthy();
    expect(screen.getByText(/「留下」加「新增」不一定等於這個策略的交易筆數。$/)).toBeTruthy();
  });

  test("says there is no ai strategy to compare when the backtest only has the baseline", () => {
    renderComparison(RULE_DETAIL.results);

    expect(screen.getByText(NO_AI_STRATEGY)).toBeTruthy();
    expect(screen.queryByRole("group", { name: COMPARISON })).toBeNull();
    expect(cellsOf(PERFORMANCE, BASELINE).slice(0, 4)).toEqual([
      BASELINE,
      "130",
      "-1,591.47",
      "-15.91%",
    ]);
  });

  test("shows dashes instead of a comparison the backend did not attach", () => {
    const withoutComparison: BacktestResult = {
      ...OUT_OF_SAMPLE_RESULT,
      comparison: null,
      verdict: null,
      out_of_sample_from: null,
    };

    renderComparison([withoutComparison]);

    expect(cellsOf(COMPARISON, EXPECTED_R)).toEqual([
      EXPECTED_R,
      "沒有結論",
      "—",
      "—",
      "—",
      "—",
      "0 / 43",
      "不知道",
    ]);
  });

  test("says there is no result when the backtest returned no strategy at all", () => {
    renderComparison([]);

    expect(screen.getByText("這個回測沒有任何策略的結果。")).toBeTruthy();
    expect(screen.getByText(NO_AI_STRATEGY)).toBeTruthy();
  });
});
