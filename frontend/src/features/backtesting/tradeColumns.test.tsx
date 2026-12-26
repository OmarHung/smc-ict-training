// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { DataTableColumn } from "@/components/DataTable";
import { AI_TRADES, TRADES } from "@/test/backtestFixtures";
import type { BacktestTrade } from "@/types/backtest";

import {
  buildTradeColumns,
  buildTradeDetailColumn,
  listScoreNames,
  tradeDetailId,
} from "./tradeColumns";

function tradeAt(trades: readonly BacktestTrade[], index: number): BacktestTrade {
  const trade = trades[index];
  if (trade === undefined) {
    throw new Error(`樣本沒有第 ${index + 1} 筆交易`);
  }
  return trade;
}

const WINNING_TRADE = tradeAt(TRADES, 0);
const LOSING_TRADE = tradeAt(TRADES, 1);
const SCORED_TRADE = tradeAt(AI_TRADES, 0);

const BASE_HEADERS = [
  "#",
  "出場時間",
  "進場時間",
  "標的",
  "定義",
  "方向",
  "進場價",
  "出場價",
  "淨損益",
  "淨 R",
  "成本",
  "出場原因",
];

function headersOf(columns: readonly DataTableColumn<BacktestTrade>[]): string[] {
  return columns.map((column) => column.header);
}

/** 把某一欄畫出來，回傳那一格的內容。 */
function renderCell(
  columns: readonly DataTableColumn<BacktestTrade>[],
  id: string,
  trade: BacktestTrade,
): HTMLElement {
  const column = columns.find((candidate) => candidate.id === id);
  if (column === undefined) {
    throw new Error(`沒有 ${id} 這一欄`);
  }
  return render(<div>{column.render(trade)}</div>).container;
}

/** 淨損益那一格的文字與顏色。 */
function renderNetProfit(trade: BacktestTrade, isOverstated: boolean) {
  const columns = buildTradeColumns({ trades: [trade], isOverstated });
  const figure = renderCell(columns, "net_pnl", trade).querySelector("span");
  return { text: figure?.textContent, classes: figure?.className.split(" ") ?? [] };
}

describe("tradeDetailId", () => {
  test("is unique per trade of the strategy", () => {
    expect(tradeDetailId({ sequence: 12 })).toBe("backtest-trade-12");
  });
});

describe("listScoreNames", () => {
  test("is empty for the trades of a rule-only strategy", () => {
    expect(listScoreNames(TRADES)).toEqual([]);
  });

  test("names each model once, in the order the scores first appear", () => {
    const trades = [
      SCORED_TRADE,
      { ...SCORED_TRADE, sequence: 2, scores: { "setup-outcome-lr v4": 0.41, "expected-r-lgbm v4": 0.2 } },
    ];

    expect(listScoreNames(trades)).toEqual(["expected-r-lgbm v4", "setup-outcome-lr v4"]);
  });
});

describe("buildTradeColumns", () => {
  test("has no score column for a rule-only strategy", () => {
    expect(headersOf(buildTradeColumns({ trades: TRADES, isOverstated: false }))).toEqual(
      BASE_HEADERS,
    );
  });

  test("keeps the same columns while the trades are still loading", () => {
    expect(headersOf(buildTradeColumns({ trades: null, isOverstated: false }))).toEqual(
      BASE_HEADERS,
    );
  });

  test("adds one column per model whose score the trades carry", () => {
    expect(headersOf(buildTradeColumns({ trades: AI_TRADES, isOverstated: false }))).toEqual([
      ...BASE_HEADERS,
      "分數：expected-r-lgbm v4",
    ]);
  });

  test("shows the score at entry, and a dash for a trade the model did not score", () => {
    const columns = buildTradeColumns({ trades: AI_TRADES, isOverstated: false });

    expect(renderCell(columns, "score:expected-r-lgbm v4", SCORED_TRADE).textContent).toBe("0.5268");
    expect(
      renderCell(columns, "score:expected-r-lgbm v4", { ...SCORED_TRADE, scores: {} }).textContent,
    ).toBe("—");
  });

  test("colours the net profit of a trade by its sign", () => {
    const profit = renderNetProfit(WINNING_TRADE, false);
    const loss = renderNetProfit(LOSING_TRADE, false);

    expect(profit.text).toBe("+153.22");
    expect(profit.classes).toContain("text-positive-ink");
    expect(loss.text).toBe("-101.43");
    expect(loss.classes).toContain("text-negative");
  });

  test("leaves a trade that broke even uncoloured", () => {
    const flat = renderNetProfit({ ...WINNING_TRADE, net_pnl: 0 }, false);

    expect(flat.text).toBe("0.00");
    expect(flat.classes).toContain("text-ink");
  });

  test("never uses the profit colour for a strategy that traded in-sample", () => {
    const profit = renderNetProfit(WINNING_TRADE, true);
    const loss = renderNetProfit(LOSING_TRADE, true);

    expect(profit.classes).toContain("text-ink");
    expect(profit.classes).not.toContain("text-positive-ink");
    expect(loss.classes).toContain("text-ink");
  });
});

describe("buildTradeDetailColumn", () => {
  test("offers to expand a collapsed row and reports which trade was toggled", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    const column = buildTradeDetailColumn(new Set(), onToggle);
    render(<div>{column.render(WINNING_TRADE)}</div>);
    const toggle = screen.getByRole("button", { name: "展開第 1 筆交易" });

    await user.click(toggle);

    expect(column.header).toBe("明細");
    expect(toggle.textContent).toBe("展開");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.getAttribute("aria-controls")).toBeNull();
    expect(onToggle).toHaveBeenCalledExactlyOnceWith(WINNING_TRADE.sequence);
  });

  test("offers to collapse an expanded row and points at its detail", () => {
    const column = buildTradeDetailColumn(new Set([WINNING_TRADE.sequence]), vi.fn());

    render(<div>{column.render(WINNING_TRADE)}</div>);

    const toggle = screen.getByRole("button", { name: "收合第 1 筆交易" });
    expect(toggle.textContent).toBe("收合");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(toggle.getAttribute("aria-controls")).toBe("backtest-trade-1");
  });

  test("names the toggle after the trade it opens, so the rows can be told apart", () => {
    const column = buildTradeDetailColumn(new Set(), vi.fn());

    render(<div>{column.render({ ...WINNING_TRADE, sequence: 12 })}</div>);

    expect(screen.getByRole("button", { name: "展開第 12 筆交易" })).toBeTruthy();
  });
});
