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
import { backtestMetricsSchema, type BacktestResult } from "@/types/backtest";

import { PerformanceReport } from "./PerformanceReport";

const TITLE = "績效報告 Performance";
const COSTS_NOTE = "以下績效皆已扣除交易成本（手續費、滑價與點差、資金費率）。";
const COSTS_NOT_DEDUCTED = "後端回報這份績效沒有扣除交易成本：不能當作績效的預期。";
const WARNINGS = "這個策略的提醒";
const IN_SAMPLE_MARK = "含樣本內 135 / 183 筆：績效高估";
const IN_SAMPLE_IMPACT =
  "這個策略有 135 筆交易在模型看過答案的期間，整體績效高估了模型的效果，不能當作績效的預期；請只看樣本外的比較。";
const NO_TRADES_MARK = "沒有任何交易";
const NO_TRADES_IMPACT = "沒有任何交易：下面的績效指標都沒有意義。";
const SMALL_SAMPLE = "樣本太少";

/** 報告裡完全沒有內容的策略：`metrics` 的每個欄位都是 null。 */
const SPARSE_RESULT: BacktestResult = { ...RULE_RESULT, metrics: backtestMetricsSchema.parse({}) };

const STRATEGIES: [string, BacktestResult][] = [
  ["the baseline", RULE_RESULT],
  ["a strategy with in-sample trades", IN_SAMPLE_RESULT],
  ["a strategy with three trades", FEW_TRADES_RESULT],
  ["a strategy with no trades", NO_TRADES_RESULT],
  ["an out-of-sample strategy", OUT_OF_SAMPLE_RESULT],
];

function renderReport(result: BacktestResult): HTMLElement {
  render(<PerformanceReport result={result} />);
  return screen.getByRole("region", { name: TITLE });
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

function factOf(listName: string, label: string): (string | null)[] {
  const fact = readFacts(listName).find(([name]) => name === label);
  if (fact === undefined) {
    throw new Error(`「${listName}」裡沒有「${label}」`);
  }
  return fact;
}

/** 表格每一列各個儲存格的文字（不含表頭）。 */
function rowsOf(name: string): (string | null)[][] {
  const table = within(screen.getByRole("group", { name })).getByRole("table");
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

/** 畫面上 `first` 是不是排在 `second` 的前面。 */
function isBefore(first: Element, second: Element): boolean {
  return (first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
}

function sectionHeadings(): (string | null)[] {
  return screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);
}

describe("PerformanceReport", () => {
  test("titles the card and names the strategy it reports on", () => {
    const report = renderReport(RULE_RESULT);

    expect(within(report).getByRole("heading", { level: 2 }).textContent).toBe(TITLE);
    expect(screen.getByText("策略：").parentElement?.textContent).toBe("策略：純規則策略");
  });

  test("lays the report out from the overview down to the signals and orders", () => {
    renderReport(RULE_RESULT);

    expect(sectionHeadings()).toEqual([
      "總覽 Overview",
      "最大回撤 Max Drawdown",
      "風險調整後的報酬 Risk-adjusted",
      "多 / 空表現 Long & Short",
      "持有時間與連續勝敗 Holding & Streaks",
      "每月報酬 Monthly Returns",
      "交易成本 Costs",
      "未扣成本（對照用）Before Costs",
      "訊號、決策與進場單 Signals, Decisions & Orders",
    ]);
  });

  test("says which trading costs have been deducted before showing any figure", () => {
    renderReport(RULE_RESULT);

    const note = screen.getByText(COSTS_NOTE);
    expect(note.textContent).toContain("已扣除交易成本（手續費、滑價與點差、資金費率）");
    expect(isBefore(note, screen.getByLabelText("總覽"))).toBe(true);
  });

  test("does not claim costs were deducted when the backend reports they were not", () => {
    renderReport({ ...RULE_RESULT, costs_included: false });

    expect(screen.getByText(COSTS_NOT_DEDUCTED)).toBeTruthy();
    expect(screen.queryByText(COSTS_NOTE)).toBeNull();
  });

  test.each(STRATEGIES)(
    "shows every backend warning of %s without any interaction",
    (_name, result) => {
      const report = renderReport(result);

      const warnings = within(screen.getByRole("note", { name: WARNINGS })).getAllByRole(
        "listitem",
      );
      expect(warnings.map((warning) => warning.textContent)).toEqual(result.metrics.warnings);
      expect(report.querySelector("details")).toBeNull();
      expect(within(report).queryAllByRole("button")).toHaveLength(0);
    },
  );

  test("puts the warnings above the overview", () => {
    renderReport(RULE_RESULT);

    const warnings = screen.getByRole("note", { name: WARNINGS });
    expect(warnings.textContent).toContain(
      "最大回撤限制在 2026-04-12T01:40:00+00:00 觸發，之後沒有再開新倉。",
    );
    expect(isBefore(warnings, screen.getByLabelText("總覽"))).toBe(true);
  });

  test("has no warning block when the strategy has no warnings", () => {
    renderReport({ ...RULE_RESULT, metrics: { ...RULE_RESULT.metrics, warnings: [] } });

    expect(screen.queryByRole("note", { name: WARNINGS })).toBeNull();
  });

  test("marks a result that includes in-sample trades right after the cost notice", () => {
    renderReport(IN_SAMPLE_RESULT);

    const mark = screen.getByText(IN_SAMPLE_MARK);
    expect(screen.getByText(IN_SAMPLE_IMPACT)).toBeTruthy();
    expect(isBefore(screen.getByText(COSTS_NOTE), mark)).toBe(true);
    expect(isBefore(mark, screen.getByRole("note", { name: WARNINGS }))).toBe(true);
    expect(isBefore(mark, screen.getByLabelText("總覽"))).toBe(true);
  });

  test("never shows the return or the net profit of an in-sample result in the profit colour", () => {
    const report = renderReport(IN_SAMPLE_RESULT);

    const returnFigure = screen.getByText("+230.17%");
    const netProfit = screen.getByText("+23,017.10");
    expect(returnFigure.className).not.toContain("text-positive-ink");
    expect(netProfit.className).not.toContain("text-positive-ink");
    expect(returnFigure.className).toContain("text-warning");
    expect(netProfit.className).toContain("text-warning");
    expect(report.querySelector(".text-positive-ink")).toBeNull();
  });

  test("labels the figures without costs as before costs and keeps them apart", () => {
    renderReport(IN_SAMPLE_RESULT);

    const figure = screen.getByText("+276.84%");
    expect(figure.closest("dd")?.previousElementSibling?.textContent).toBe("總報酬率（未扣成本）");
    expect(figure.className).toContain("text-muted");
    expect(readFacts("未扣成本的數字").every(([label]) => label?.includes("未扣成本"))).toBe(true);
    expect(readFacts("總覽").some(([label]) => label?.includes("未扣成本"))).toBe(false);
  });

  test("does not mark the baseline, which has no in-sample period", () => {
    renderReport(RULE_RESULT);

    expect(screen.queryByText(/含樣本內/)).toBeNull();
    expect(screen.queryByText(/在模型看過答案的期間/)).toBeNull();
    expect(screen.queryByText(NO_TRADES_MARK)).toBeNull();
  });

  test("does not mark a strategy whose trades are all out of sample", () => {
    renderReport(OUT_OF_SAMPLE_RESULT);

    expect(screen.queryByText(/含樣本內/)).toBeNull();
    expect(screen.queryByText(/在模型看過答案的期間/)).toBeNull();
  });

  test("warns that an AI strategy with an unknown training period proves nothing about the model", () => {
    renderReport({ ...OUT_OF_SAMPLE_RESULT, in_sample_trades: null, out_of_sample_from: null });

    const mark = screen.getByText("不知道樣本外的界線：不能當作模型有效的證據");
    expect(
      screen.getByText(
        "後端不知道這個模型的訓練資料涵蓋到什麼時候，分不出樣本外的期間：這個策略的績效可能包含模型看過答案的期間，不能當作模型有效的證據。",
      ),
    ).toBeTruthy();
    expect(isBefore(mark, screen.getByLabelText("總覽"))).toBe(true);
  });

  test("says up front that a strategy without trades has no meaningful figures", () => {
    renderReport(NO_TRADES_RESULT);

    const mark = screen.getByText(NO_TRADES_MARK);
    expect(screen.getByText(NO_TRADES_IMPACT)).toBeTruthy();
    expect(isBefore(mark, screen.getByLabelText("總覽"))).toBe(true);
  });

  test("shows dashes with the backend reasons, not zeros, for a strategy that never traded", () => {
    renderReport(NO_TRADES_RESULT);

    expect(factOf("風險調整後的報酬", "Sharpe")).toEqual([
      "Sharpe",
      "—",
      "每日權益沒有波動，比值沒有定義",
    ]);
    expect(factOf("總覽", "勝率")).toEqual(["勝率", "—", "沒有交易"]);
    expect(screen.queryByText("0.0%")).toBeNull();
  });

  test("explains what could not be computed for a strategy with three trades", () => {
    renderReport(FEW_TRADES_RESULT);

    expect(screen.getByText("沒有獲利的交易")).toBeTruthy();
    expect(screen.getByText(SMALL_SAMPLE)).toBeTruthy();
    expect(screen.getByText("含樣本內 3 / 3 筆：績效高估")).toBeTruthy();
    expect(factOf("總覽", "平均獲利 R")).toEqual(["平均獲利 R", "—", "沒有獲利的交易"]);
  });

  test("shows the loss and the unrecovered drawdown of the baseline", () => {
    renderReport(RULE_RESULT);

    expect(factOf("總覽", "總報酬率")[1]).toBe("-15.91%");
    expect(factOf("總覽", "淨損益")[1]).toBe("-1,591.47");
    expect(factOf("最大回撤", "最大回撤")[1]).toBe("20.83%");
    expect(factOf("最大回撤", "回復時間")[1]).toBe("尚未回復");
    expect(screen.queryByText(SMALL_SAMPLE)).toBeNull();
  });

  test("shows the monthly returns, the cost breakdown and both sides of the baseline", () => {
    renderReport(RULE_RESULT);

    expect(rowsOf("每月報酬")).toHaveLength(12);
    expect(rowsOf("每月報酬")[0]).toEqual([
      "2026-01",
      "10,000.00",
      "9,747.16",
      "-252.84",
      "-2.53%",
      "28",
    ]);
    expect(rowsOf("交易成本")).toEqual([
      ["手續費", "1,229.70", "12.30%"],
      ["滑價與點差", "341.49", "3.41%"],
      ["資金費率", "0.00", "0.00%"],
      ["合計", "1,571.19", "15.71%"],
    ]);
    expect(rowsOf("多 / 空表現").map(([direction, trades]) => [direction, trades])).toEqual([
      ["做多 Long", "63"],
      ["做空 Short", "67"],
    ]);
  });

  test("shows the decisions and what happened to the entry orders of the baseline", () => {
    renderReport(RULE_RESULT);

    expect(rowsOf("決策結果")).toHaveLength(10);
    expect(rowsOf("決策結果")[0]).toEqual(["拒絕 Reject：規則引擎不認為 Setup 成立", "3,976"]);
    expect(rowsOf("進場單的結果")).toEqual([
      ["成交", "130"],
      ["成交前價格先到停利", "73"],
      ["到期沒有成交", "27"],
      ["保證金不足", "7"],
      ["Setup 失效", "4"],
    ]);
    expect(factOf("訊號與回測過程", "送進決策引擎的 Setup")[1]).toBe("6,352 個");
  });

  test("renders dashes and says what is missing for a report with no content", () => {
    renderReport(SPARSE_RESULT);

    expect(screen.queryByRole("note", { name: WARNINGS })).toBeNull();
    expect(readFacts("最大回撤").map(([, value]) => value)).toEqual(["—", "—", "—", "—", "—"]);
    expect(readFacts("風險調整後的報酬").map(([, value, note]) => [value, note])).toEqual([
      ["—", "後端沒有說明原因"],
      ["—", "後端沒有說明原因"],
      ["—", "後端沒有說明原因"],
    ]);
    expect(readFacts("未扣成本的數字").map(([, value]) => value)).toEqual(["—", "—", "—"]);
    expect(rowsOf("多 / 空表現")[0]).toEqual(["做多 Long", "—", "—", "—", "—", "—", "—", "—"]);
    expect(screen.getByText("績效報告沒有每月報酬（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("績效報告沒有交易成本的明細（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("績效報告沒有決策結果的統計（沒有資料）。")).toBeTruthy();
    expect(screen.getByText("績效報告沒有進場單結果的統計（沒有資料）。")).toBeTruthy();
    expect(sectionHeadings()).toHaveLength(9);
  });
});
