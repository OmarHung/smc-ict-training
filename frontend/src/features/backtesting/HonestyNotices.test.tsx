// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import {
  IN_SAMPLE_RESULT,
  NO_TRADES_RESULT,
  OUT_OF_SAMPLE_RESULT,
  RULE_RESULT,
} from "@/test/backtestFixtures";
import type { BacktestResultSummary } from "@/types/backtest";

import { formatSignedMoney, formatSignedPercent } from "./backtestFormat";
import { describeVerdict } from "./backtestLabels";
import { COSTS_INCLUDED_NOTE } from "./backtests";
import {
  CostNotice,
  InSampleMark,
  NetProfitFigure,
  NoTradesMark,
  ReturnFigure,
  SmallSampleMark,
  StrategyVerdict,
  WarningList,
} from "./HonestyNotices";

const PROFIT_CLASS = "text-positive-ink";
const LOSS_CLASS = "text-negative";
const OVERSTATED_CLASS = "text-warning";

/** 把真實的策略摘要改成另一種情況（賠錢、沒有結論…），其他欄位維持後端回的值。 */
function withFigures(overrides: Partial<BacktestResultSummary>): BacktestResultSummary {
  return { ...RULE_RESULT, ...overrides };
}

describe("CostNotice", () => {
  test("says which costs the performance is net of", () => {
    render(<CostNotice costsIncluded />);

    expect(screen.getByRole("note").textContent).toBe(`以下績效皆${COSTS_INCLUDED_NOTE}。`);
  });

  test("says so, as a warning, when the backend reports the costs were not deducted", () => {
    render(<CostNotice costsIncluded={false} />);

    const note = screen.getByRole("note");
    expect(note.textContent).toBe("後端回報這份績效沒有扣除交易成本：不能當作績效的預期。");
    expect(note.textContent).not.toContain("已扣除");
    expect(note.classList.contains(OVERSTATED_CLASS)).toBe(true);
  });
});

describe("InSampleMark", () => {
  test("marks a strategy whose trades include the period the model was trained on", () => {
    const { in_sample_trades: inSample, trade_count: total } = IN_SAMPLE_RESULT;

    render(<InSampleMark result={IN_SAMPLE_RESULT} />);

    expect(screen.getByText(`含樣本內 ${inSample} / ${total} 筆：績效高估`)).toBeTruthy();
  });

  test("shows nothing for the baseline", () => {
    const { container } = render(<InSampleMark result={RULE_RESULT} />);

    expect(container.innerHTML).toBe("");
  });
});

describe("SmallSampleMark", () => {
  test("marks a strategy with too few trades to mean anything", () => {
    render(<SmallSampleMark result={{ ...RULE_RESULT, trade_count: 5, is_small_sample: true }} />);

    expect(screen.getByText("只有 5 筆交易：樣本太少")).toBeTruthy();
  });

  test("shows nothing for a strategy with enough trades", () => {
    const { container } = render(<SmallSampleMark result={RULE_RESULT} />);

    expect(RULE_RESULT.is_small_sample).toBe(false);
    expect(container.innerHTML).toBe("");
  });

  test("leaves a strategy that never traded to the no-trades mark", () => {
    const { container } = render(<SmallSampleMark result={NO_TRADES_RESULT} />);

    expect(NO_TRADES_RESULT.is_small_sample).toBe(true);
    expect(container.innerHTML).toBe("");
  });
});

describe("NoTradesMark", () => {
  test("marks a strategy that never traded", () => {
    render(<NoTradesMark result={NO_TRADES_RESULT} />);

    expect(screen.getByText("沒有任何交易")).toBeTruthy();
  });

  test("shows nothing for a strategy with trades", () => {
    const { container } = render(<NoTradesMark result={RULE_RESULT} />);

    expect(container.innerHTML).toBe("");
  });
});

describe("ReturnFigure", () => {
  test("shows a gain made out of sample in the profit colour", () => {
    const result = withFigures({ total_return_pct: 12.5 });

    render(<ReturnFigure result={result} />);

    expect(screen.getByText("+12.50%").classList.contains(PROFIT_CLASS)).toBe(true);
  });

  test("shows a loss in the loss colour", () => {
    const result = withFigures({ total_return_pct: -15.91 });

    render(<ReturnFigure result={result} />);

    expect(screen.getByText("-15.91%").classList.contains(LOSS_CLASS)).toBe(true);
  });

  test("never shows an in-sample gain in the profit colour", () => {
    render(<ReturnFigure result={IN_SAMPLE_RESULT} />);

    const figure = screen.getByText(formatSignedPercent(IN_SAMPLE_RESULT.total_return_pct));
    expect(IN_SAMPLE_RESULT.total_return_pct).toBeGreaterThan(0);
    expect(figure.classList.contains(OVERSTATED_CLASS)).toBe(true);
    expect(figure.classList.contains(PROFIT_CLASS)).toBe(false);
  });

  test("shows the return of a strategy that never traded without a profit or loss colour", () => {
    render(<ReturnFigure result={NO_TRADES_RESULT} />);

    const figure = screen.getByText(formatSignedPercent(NO_TRADES_RESULT.total_return_pct));
    expect(figure.classList.contains(PROFIT_CLASS)).toBe(false);
    expect(figure.classList.contains(LOSS_CLASS)).toBe(false);
  });
});

describe("NetProfitFigure", () => {
  test("shows a profit made out of sample in the profit colour", () => {
    const result = withFigures({ net_profit: 1250.5, total_return_pct: 12.505 });

    render(<NetProfitFigure result={result} />);

    expect(screen.getByText("+1,250.50").classList.contains(PROFIT_CLASS)).toBe(true);
  });

  test("shows a loss in the loss colour", () => {
    const result = withFigures({ net_profit: -1591.47, total_return_pct: -15.91 });

    render(<NetProfitFigure result={result} />);

    expect(screen.getByText("-1,591.47").classList.contains(LOSS_CLASS)).toBe(true);
  });

  test("never shows an in-sample profit in the profit colour", () => {
    render(<NetProfitFigure result={IN_SAMPLE_RESULT} />);

    const figure = screen.getByText(formatSignedMoney(IN_SAMPLE_RESULT.net_profit));
    expect(figure.classList.contains(OVERSTATED_CLASS)).toBe(true);
    expect(figure.classList.contains(PROFIT_CLASS)).toBe(false);
  });
});

describe("StrategyVerdict", () => {
  test("shows the backend's verdict for a strategy compared with the baseline", () => {
    const expected = describeVerdict(OUT_OF_SAMPLE_RESULT.verdict ?? "");

    render(<StrategyVerdict result={OUT_OF_SAMPLE_RESULT} />);

    expect(OUT_OF_SAMPLE_RESULT.verdict).not.toBeNull();
    expect(screen.getByText(expected.label)).toBeTruthy();
  });

  test.each([
    ["improved", "樣本外有改善"],
    ["worse", "樣本外變差"],
    ["inconclusive", "看不出差別"],
    ["insufficient_data", "資料不足，不下結論"],
  ])("words the %s verdict as %s", (verdict, label) => {
    render(<StrategyVerdict result={withFigures({ is_baseline: false, verdict })} />);

    expect(screen.getByText(label)).toBeTruthy();
  });

  test("says the baseline is the baseline instead of giving it a verdict", () => {
    render(<StrategyVerdict result={RULE_RESULT} />);

    expect(screen.getByText("基準")).toBeTruthy();
  });

  test("says there is no verdict for a filter the backend did not judge", () => {
    render(<StrategyVerdict result={withFigures({ is_baseline: false, verdict: null })} />);

    expect(screen.getByText("沒有結論")).toBeTruthy();
  });
});

describe("WarningList", () => {
  const WARNINGS = [
    "回測期間與模型的訓練期間重疊：樣本內的績效會高估",
    "樣本外只有 12 筆交易：不足以下結論",
  ];

  test("lists every warning of the backend in full, under its title", () => {
    render(<WarningList title="績效的提醒" warnings={WARNINGS} />);

    const note = screen.getByRole("note", { name: "績效的提醒" });
    const items = within(note).getAllByRole("listitem");
    expect(within(note).getByText("績效的提醒")).toBeTruthy();
    expect(items.map((item) => item.textContent)).toEqual(WARNINGS);
  });

  test("keeps the warnings open: there is nothing to expand", () => {
    render(<WarningList title="績效的提醒" warnings={WARNINGS} />);

    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("group")).toBeNull();
  });

  test("takes no space when there is no warning", () => {
    const { container } = render(<WarningList title="績效的提醒" warnings={[]} />);

    expect(container.innerHTML).toBe("");
  });
});
