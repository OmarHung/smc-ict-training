// @vitest-environment happy-dom
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { BACKTEST_OPTIONS } from "@/test/backtestFixtures";

import { initialBacktestFormValues, type BacktestFormErrors } from "./backtestFormValues";
import { CostFields } from "./CostFields";

const VALUES = initialBacktestFormValues(BACKTEST_OPTIONS);
const NO_ERRORS: BacktestFormErrors = {};

describe("CostFields", () => {
  test("groups the two fees, the slippage and the spread with the backend defaults", () => {
    render(<CostFields errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />);

    const group = within(screen.getByRole("group", { name: "交易成本 Costs" }));
    expect(group.getByLabelText<HTMLInputElement>("掛單手續費 % maker_fee_pct").value).toBe("0.02");
    expect(group.getByLabelText<HTMLInputElement>("吃單手續費 % taker_fee_pct").value).toBe("0.05");
    expect(group.getByLabelText<HTMLInputElement>("滑價 % slippage_pct").value).toBe("0.02");
    expect(group.getByLabelText<HTMLInputElement>("點差 % spread_pct").value).toBe("0.01");
  });

  test("states that costs are always included and that the defaults are not an exchange's quote", () => {
    render(<CostFields errors={NO_ERRORS} onChange={vi.fn()} values={VALUES} />);

    expect(
      screen.getByText(
        "回測一定包含交易成本：吃單手續費必須大於 0，滑價與點差不可以都是 0。這些預設值是保守的起點，不是任何交易所的報價，請依實際費率調整。",
      ),
    ).toBeTruthy();
  });

  test("shows why a zero taker fee is refused", () => {
    const errors: BacktestFormErrors = {
      takerFeePct: "請輸入大於 0、不超過 5 的數值：回測必須包含手續費。",
    };

    render(<CostFields errors={errors} onChange={vi.fn()} values={VALUES} />);

    expect(screen.getByRole("alert").textContent).toBe(
      "請輸入大於 0、不超過 5 的數值：回測必須包含手續費。",
    );
  });

  test("reports the cost that was changed", () => {
    const onChange = vi.fn();
    render(<CostFields errors={NO_ERRORS} onChange={onChange} values={VALUES} />);

    fireEvent.change(screen.getByLabelText("滑價 % slippage_pct"), { target: { value: "0.03" } });

    expect(onChange).toHaveBeenCalledExactlyOnceWith("slippagePct", "0.03");
  });
});
