// @vitest-environment happy-dom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { BACKTEST_OPTIONS } from "@/test/backtestFixtures";

import { initialBacktestFormValues, type BacktestFormErrors } from "./backtestFormValues";
import { RiskSettings } from "./RiskSettings";

const VALUES = initialBacktestFormValues(BACKTEST_OPTIONS);
const NO_ERRORS: BacktestFormErrors = {};
const SUMMARY = "進階設定：風險限制";

function section(): HTMLDetailsElement {
  const details = screen.getByText(SUMMARY).closest("details");
  if (details === null) {
    throw new Error("找不到進階設定的區塊");
  }
  return details;
}

/** 瀏覽器在使用者展開或收合之後發出的事件。 */
function toggle(isOpen: boolean) {
  const details = section();
  details.open = isOpen;
  fireEvent(details, new Event("toggle"));
}

describe("RiskSettings", () => {
  test("starts collapsed, holding the six limits with the backend defaults", () => {
    render(<RiskSettings errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />);

    expect(section().open).toBe(false);
    const values = [
      "最大槓桿 max_leverage",
      "單日最大虧損 % max_daily_loss_pct",
      "最大回撤 % max_drawdown_pct",
      "最多同時持有部位數 max_open_positions",
      "總曝險上限 % max_total_exposure_pct",
      "最多連續虧損筆數 max_consecutive_losses",
    ].map((label) => screen.getByLabelText<HTMLInputElement>(label).value);
    expect(values).toEqual(["5", "3", "20", "3", "300", "4"]);
  });

  test("says that leaving a limit blank means no limit", () => {
    render(<RiskSettings errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />);

    expect(
      screen.getByText(
        "帳戶層級的風險限制，一開始是後端的預設值。除了最大槓桿，每一項留白都表示不限制。",
      ),
    ).toBeTruthy();
  });

  test("opens by itself when one of its limits has an error", () => {
    const errors: BacktestFormErrors = {
      maxDrawdownPct: "請輸入大於 0、不超過 100 的數值，或留白表示不限制。",
    };

    render(<RiskSettings errors={errors} onChange={vi.fn()} values={VALUES} />);

    expect(section().open).toBe(true);
    expect(screen.getByRole("alert").textContent).toBe(
      "請輸入大於 0、不超過 100 的數值，或留白表示不限制。",
    );
  });

  test("stays collapsed when the only errors belong to other parts of the form", () => {
    const errors: BacktestFormErrors = { leverage: "請輸入大於 0、不超過 125 的數值。" };

    render(<RiskSettings errors={errors} onChange={vi.fn()} values={VALUES} />);

    expect(section().open).toBe(false);
  });

  test("stays the way the user left it across renders", () => {
    const { rerender } = render(
      <RiskSettings errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />,
    );

    toggle(true);
    rerender(<RiskSettings errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />);
    expect(section().open).toBe(true);

    toggle(false);
    rerender(<RiskSettings errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />);
    expect(section().open).toBe(false);
  });

  test("reports the limit that was changed", () => {
    const onChange = vi.fn();
    render(<RiskSettings errors={NO_ERRORS} onChange={onChange} values={VALUES} />);

    fireEvent.change(screen.getByLabelText("最大回撤 % max_drawdown_pct"), {
      target: { value: "" },
    });

    expect(onChange).toHaveBeenCalledExactlyOnceWith("maxDrawdownPct", "");
  });
});
