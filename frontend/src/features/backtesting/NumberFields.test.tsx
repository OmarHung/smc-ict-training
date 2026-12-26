// @vitest-environment happy-dom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { BACKTEST_OPTIONS } from "@/test/backtestFixtures";

import { ACCOUNT_FIELDS, NUMBER_FIELD_SPECS } from "./backtestFormFields";
import { initialBacktestFormValues, type BacktestFormErrors } from "./backtestFormValues";
import { NumberFields } from "./NumberFields";

const VALUES = initialBacktestFormValues(BACKTEST_OPTIONS);
const NO_ERRORS: BacktestFormErrors = {};

describe("NumberFields", () => {
  test("shows one field per rule, with its value and what may be entered", () => {
    render(
      <NumberFields errors={NO_ERRORS} onChange={vi.fn()} specs={ACCOUNT_FIELDS} values={VALUES} />,
    );

    const fields = screen.getAllByRole<HTMLInputElement>("textbox");
    expect(fields.map((field) => field.value)).toEqual(["10000", "3", "1"]);
    expect(screen.getByLabelText<HTMLInputElement>("槓桿 leverage").value).toBe("3");
    expect(
      screen.getByText(
        "下單使用的槓桿倍數；不可以超過進階設定裡的最大槓桿。可填大於 0、不超過 125 的數值。",
      ),
    ).toBeTruthy();
  });

  test("asks for a numeric keypad on count fields and a decimal one elsewhere", () => {
    const specs = [NUMBER_FIELD_SPECS.maxOpenPositions, NUMBER_FIELD_SPECS.maxDrawdownPct];

    render(<NumberFields errors={NO_ERRORS} onChange={vi.fn()} specs={specs} values={VALUES} />);

    const modes = screen.getAllByRole("textbox").map((field) => field.getAttribute("inputmode"));
    expect(modes).toEqual(["numeric", "decimal"]);
  });

  test("shows the error of a field next to it", () => {
    const errors: BacktestFormErrors = { leverage: "請輸入大於 0、不超過 125 的數值。" };

    render(
      <NumberFields errors={errors} onChange={vi.fn()} specs={ACCOUNT_FIELDS} values={VALUES} />,
    );

    expect(screen.getByRole("alert").textContent).toBe("請輸入大於 0、不超過 125 的數值。");
    expect(screen.getByLabelText("槓桿 leverage").getAttribute("aria-invalid")).toBe("true");
  });

  test("reports which field changed and the text that was typed", () => {
    const onChange = vi.fn();
    render(
      <NumberFields errors={NO_ERRORS} onChange={onChange} specs={ACCOUNT_FIELDS} values={VALUES} />,
    );

    fireEvent.change(screen.getByLabelText("每筆風險 % risk_pct"), { target: { value: "0.5" } });

    expect(onChange).toHaveBeenCalledExactlyOnceWith("riskPct", "0.5");
  });
});
