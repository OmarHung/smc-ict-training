// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { IN_SAMPLE_RESULT, NO_TRADES_RESULT, RULE_RESULT } from "@/test/backtestFixtures";
import { backtestMetricsSchema, type BacktestMetrics } from "@/types/backtest";

import { ActivitySection } from "./ActivitySection";

/** 後端完全沒有附上任何內容的報告：每個欄位都是 null。 */
const EMPTY_METRICS: BacktestMetrics = backtestMetricsSchema.parse({});

const FACTS = "訊號與回測過程";
const DECISION_TABLE = "決策結果";
const ORDER_TABLE = "進場單的結果";
const NO_DECISIONS = "績效報告沒有決策結果的統計（沒有資料）。";
const NO_ORDERS = "績效報告沒有進場單結果的統計（沒有資料）。";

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

/** 清單裡每一項的名稱與值。 */
function readFacts(listName: string): (string | null)[][] {
  const terms = Array.from(screen.getByLabelText(listName).querySelectorAll("dt"));
  return terms.map((term) => [term.textContent, term.nextElementSibling?.textContent ?? null]);
}

describe("ActivitySection", () => {
  test("heads the section and each of its two tables", () => {
    render(<ActivitySection metrics={RULE_RESULT.metrics} />);

    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(
      "訊號、決策與進場單 Signals, Decisions & Orders",
    );
    expect(
      screen.getAllByRole("heading", { level: 4 }).map((heading) => heading.textContent),
    ).toEqual(["決策結果 Decisions", "進場單的結果 Orders"]);
    expect(headersOf(DECISION_TABLE)).toEqual(["決策結果", "次數"]);
    expect(headersOf(ORDER_TABLE)).toEqual(["進場單的結果", "次數"]);
  });

  test("shows the signals, the settlements, the forced exits and when trading stopped", () => {
    render(<ActivitySection metrics={RULE_RESULT.metrics} />);

    expect(readFacts(FACTS)).toEqual([
      ["送進決策引擎的 Setup", "6,352 個"],
      ["資金費率結算", "0 次"],
      ["回測結束時強制平倉", "0 筆"],
      ["風險限制讓策略停止開新倉的時間", "2026-04-12 01:40 UTC"],
      ["帳戶權益歸零的時間", "—"],
      ["停損移動（保本、移動停損）", "—"],
    ]);
  });

  test("shows a dash when trading was never halted", () => {
    render(<ActivitySection metrics={IN_SAMPLE_RESULT.metrics} />);

    expect(readFacts(FACTS)).toEqual([
      ["送進決策引擎的 Setup", "5,002 個"],
      ["資金費率結算", "56 次"],
      ["回測結束時強制平倉", "0 筆"],
      ["風險限制讓策略停止開新倉的時間", "—"],
      ["帳戶權益歸零的時間", "—"],
      ["停損移動（保本、移動停損）", "—"],
    ]);
  });

  test("lists the decisions from the most frequent to the least with readable names", () => {
    render(<ActivitySection metrics={RULE_RESULT.metrics} />);

    expect(rowsOf(DECISION_TABLE)).toEqual([
      ["拒絕 Reject：規則引擎不認為 Setup 成立", "3,976"],
      ["等待 Wait：風險限制：回撤達到上限", "1,748"],
      ["等待 Wait：風險限制：連續虧損後的冷卻期", "157"],
      ["等待 Wait：風險限制：同一個標的已經有部位或掛單", "150"],
      ["賣出 Sell", "126"],
      ["買進 Buy", "115"],
      ["拒絕 Reject：停損距離不合規定", "43"],
      ["拒絕 Reject：算不出可以下單的部位大小", "22"],
      ["等待 Wait：風險限制：相關商品同方向的風險達到上限", "10"],
      ["等待 Wait：風險限制：當日虧損達到上限", "5"],
    ]);
  });

  test("lists what happened to the entry orders", () => {
    render(<ActivitySection metrics={RULE_RESULT.metrics} />);

    expect(rowsOf(ORDER_TABLE)).toEqual([
      ["成交", "130"],
      ["成交前價格先到停利", "73"],
      ["到期沒有成交", "27"],
      ["保證金不足", "7"],
      ["Setup 失效", "4"],
    ]);
  });

  test("shows the decisions and the single expired order of a strategy that never traded", () => {
    render(<ActivitySection metrics={NO_TRADES_RESULT.metrics} />);

    expect(rowsOf(DECISION_TABLE)).toEqual([
      ["拒絕 Reject：規則引擎不認為 Setup 成立", "3,128"],
      ["拒絕 Reject：模型分數沒有達到門檻", "1,833"],
      ["拒絕 Reject：停損距離不合規定", "40"],
      ["買進 Buy", "1"],
    ]);
    expect(rowsOf(ORDER_TABLE)).toEqual([["到期沒有成交", "1"]]);
  });

  test("says there is no data when the report has neither decisions nor orders", () => {
    render(<ActivitySection metrics={EMPTY_METRICS} />);

    expect(screen.getByText(NO_DECISIONS)).toBeTruthy();
    expect(screen.getByText(NO_ORDERS)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(readFacts(FACTS).map(([, value]) => value)).toEqual(["—", "—", "—", "—", "—", "—"]);
  });
});
