// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import {
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  OUT_OF_SAMPLE_RESULT,
  RULE_RESULT,
} from "@/test/backtestFixtures";
import { backtestMetricsSchema, type BacktestMetrics } from "@/types/backtest";

import { CostSection, DirectionSection, MonthlySection } from "./PerformanceTables";

/** 後端完全沒有附上任何內容的報告：每個欄位都是 null。 */
const EMPTY_METRICS: BacktestMetrics = backtestMetricsSchema.parse({});

const DIRECTION_TABLE = "多 / 空表現";
const MONTHLY_TABLE = "每月報酬";
const COST_TABLE = "交易成本";
const COST_FACTS = "成本的影響";
const NO_MONTHLY_DATA = "績效報告沒有每月報酬（沒有資料）。";
const NO_COST_DATA = "績效報告沒有交易成本的明細（沒有資料）。";

function tableOf(name: string): HTMLElement {
  return within(screen.getByRole("group", { name })).getByRole("table");
}

function headersOf(name: string): (string | null)[] {
  return within(tableOf(name))
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

/** 表格每一列各個儲存格的文字（不含表頭）。 */
function rowsOf(name: string): (string | null)[][] {
  return within(tableOf(name))
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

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

/** 表格裡有沒有用到獲利或虧損的顏色。 */
function hasProfitOrLossColour(name: string): boolean {
  return tableOf(name).querySelector(".text-positive-ink, .text-negative") !== null;
}

describe("DirectionSection", () => {
  test("shows the statistics of the long side and the short side", () => {
    render(<DirectionSection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("多 / 空表現 Long & Short");
    expect(headersOf(DIRECTION_TABLE)).toEqual([
      "方向",
      "筆數",
      "勝率",
      "淨損益",
      "獲利因子",
      "平均 R",
      "期望值",
      "平均持有時間",
    ]);
    expect(rowsOf(DIRECTION_TABLE)).toEqual([
      ["做多 Long", "63", "36.5%", "-206.58", "0.94", "-0.13 R", "-3.28", "4 小時 58 分"],
      ["做空 Short", "67", "34.3%", "-1,384.89", "0.60", "-0.27 R", "-20.67", "4 小時 21 分"],
    ]);
  });

  test("shows dashes, not zeros, for the statistics a side without trades cannot have", () => {
    render(<DirectionSection metrics={NO_TRADES_RESULT.metrics} />);

    expect(rowsOf(DIRECTION_TABLE)).toEqual([
      ["做多 Long", "0", "—", "0.00", "—", "—", "—", "—"],
      ["做空 Short", "0", "—", "0.00", "—", "—", "—", "—"],
    ]);
  });

  test("keeps both rows as dashes when the report has neither side", () => {
    render(<DirectionSection metrics={EMPTY_METRICS} />);

    expect(rowsOf(DIRECTION_TABLE)).toEqual([
      ["做多 Long", "—", "—", "—", "—", "—", "—", "—"],
      ["做空 Short", "—", "—", "—", "—", "—", "—", "—"],
    ]);
  });

  test("does not colour the figures of a result that includes in-sample trades", () => {
    render(<DirectionSection metrics={IN_SAMPLE_RESULT.metrics} />);

    expect(rowsOf(DIRECTION_TABLE)[0]?.[3]).toBe("+11,855.39");
    expect(hasProfitOrLossColour(DIRECTION_TABLE)).toBe(false);
  });
});

describe("MonthlySection", () => {
  test("shows the equity, the result and the closed trades of every month", () => {
    render(<MonthlySection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("每月報酬 Monthly Returns");
    expect(headersOf(MONTHLY_TABLE)).toEqual([
      "月份 (UTC)",
      "期初權益",
      "期末權益",
      "淨損益",
      "報酬率",
      "當月出場筆數",
    ]);
    const rows = rowsOf(MONTHLY_TABLE);
    expect(rows).toHaveLength(12);
    expect(rows.slice(0, 3)).toEqual([
      ["2026-01", "10,000.00", "9,747.16", "-252.84", "-2.53%", "28"],
      ["2026-02", "9,747.16", "9,065.54", "-681.62", "-6.99%", "29"],
      ["2026-03", "9,065.54", "9,096.94", "+31.40", "+0.35%", "51"],
    ]);
  });

  test("says what the returns are based on", () => {
    render(<MonthlySection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByText("以權益計算（含未實現損益）；筆數是當月出場的交易。")).toBeTruthy();
  });

  test("does not colour the monthly figures", () => {
    render(<MonthlySection metrics={IN_SAMPLE_RESULT.metrics} />);

    expect(rowsOf(MONTHLY_TABLE)[0]).toEqual([
      "2026-04",
      "10,000.00",
      "11,446.92",
      "+1,446.92",
      "+14.47%",
      "13",
    ]);
    expect(hasProfitOrLossColour(MONTHLY_TABLE)).toBe(false);
  });

  test("says there is no data when the report has no monthly returns", () => {
    render(<MonthlySection metrics={EMPTY_METRICS} />);

    expect(screen.getByText(NO_MONTHLY_DATA)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("says there is no data when the list of months is empty", () => {
    render(<MonthlySection metrics={{ ...RULE_RESULT.metrics, monthly_returns: [] }} />);

    expect(screen.getByText(NO_MONTHLY_DATA)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });
});

describe("CostSection", () => {
  test("breaks the costs down into fees, slippage and funding with their total", () => {
    render(<CostSection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("交易成本 Costs");
    expect(headersOf(COST_TABLE)).toEqual(["成本項目", "金額", "占起始資金"]);
    expect(rowsOf(COST_TABLE)).toEqual([
      ["手續費", "1,229.70", "12.30%"],
      ["滑價與點差", "341.49", "3.41%"],
      ["資金費率", "0.00", "0.00%"],
      ["合計", "1,571.19", "15.71%"],
    ]);
  });

  test("says the costs are already deducted and what a negative funding amount means", () => {
    render(<CostSection metrics={RULE_RESULT.metrics} />);

    expect(
      screen.getByText(
        "這些成本已經從上面的績效裡扣掉。資金費率是負值時代表收到資金費（收入），不是成本。",
      ),
    ).toBeTruthy();
  });

  test("shows funding that was received as a negative amount", () => {
    render(<CostSection metrics={OUT_OF_SAMPLE_RESULT.metrics} />);

    expect(rowsOf(COST_TABLE)).toEqual([
      ["手續費", "345.05", "3.45%"],
      ["滑價與點差", "94.31", "0.94%"],
      ["資金費率", "-1.19", "-0.01%"],
      ["合計", "438.18", "4.38%"],
    ]);
  });

  test("shows how many r each trade lost to costs and their share of the gross profit", () => {
    render(<CostSection metrics={IN_SAMPLE_RESULT.metrics} />);

    expect(readFacts(COST_FACTS)).toEqual([
      ["平均每筆交易的成本", "0.16 R", null],
      ["成本占獲利（未扣成本）的比例", "16.86%", null],
    ]);
  });

  test("shows a dash with the reason when the result before costs is not a profit", () => {
    render(<CostSection metrics={RULE_RESULT.metrics} />);

    expect(readFacts(COST_FACTS)).toEqual([
      ["平均每筆交易的成本", "0.27 R", null],
      ["成本占獲利（未扣成本）的比例", "—", "未扣成本的損益不是正的，沒有這個比例"],
    ]);
  });

  test("says there is no data when the report has no cost breakdown", () => {
    render(<CostSection metrics={EMPTY_METRICS} />);

    expect(screen.getByText(NO_COST_DATA)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByLabelText(COST_FACTS)).toBeNull();
  });
});
