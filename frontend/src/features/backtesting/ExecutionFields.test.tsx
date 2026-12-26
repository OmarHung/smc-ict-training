// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { BACKTEST_OPTIONS } from "@/test/backtestFixtures";
import type { BacktestOptions } from "@/types/backtest";

import {
  initialBacktestFormValues,
  type BacktestFormErrors,
  type BacktestFormValues,
} from "./backtestFormValues";
import { ExecutionFields } from "./ExecutionFields";

const TIMEFRAME_LEGEND = "撮合時間框架 execution.timeframe";
const ENTRY_ORDER_LEGEND = "進場方式 execution.entry_order";
const TIMEFRAME_RULE = "用哪個時間框架的 K 線撮合；不可以大於所選 Setup 定義裡最小的時間框架。";

type FieldsOptions = {
  options?: BacktestOptions;
  values?: Partial<BacktestFormValues>;
  errors?: BacktestFormErrors;
  onChange?: (patch: Partial<BacktestFormValues>) => void;
};

function renderFields({
  options = BACKTEST_OPTIONS,
  values = {},
  errors = {},
  onChange = vi.fn(),
}: FieldsOptions = {}) {
  render(
    <ExecutionFields
      errors={errors}
      onChange={onChange}
      options={options}
      values={{ ...initialBacktestFormValues(options), ...values }}
    />,
  );
}

function radios(legend: string): [string | null | undefined, boolean][] {
  return within(screen.getByRole("group", { name: legend }))
    .getAllByRole<HTMLInputElement>("radio")
    .map((radio) => [radio.closest("label")?.textContent, radio.checked]);
}

describe("ExecutionFields", () => {
  test("offers the execution timeframes the backend lists, with the default chosen", () => {
    renderFields();

    expect(radios(TIMEFRAME_LEGEND)).toEqual([
      ["1m", false],
      ["5m", true],
      ["15m", false],
      ["1H", false],
      ["4H", false],
      ["1D", false],
    ]);
  });

  test("states the timeframe rule before any definition is chosen", () => {
    renderFields();

    expect(screen.getByText(TIMEFRAME_RULE)).toBeTruthy();
  });

  test("names the smallest timeframe among the chosen definitions", () => {
    renderFields({ values: { definitions: ["order_block_retest_1h", "judas_swing_15m"] } });

    expect(
      screen.getByText(`${TIMEFRAME_RULE}目前所選定義裡最小的是 15m（judas_swing_15m）。`),
    ).toBeTruthy();
  });

  test("offers the entry orders the backend lists and says how each one is placed", () => {
    renderFields();

    expect(radios(ENTRY_ORDER_LEGEND)).toEqual([
      ["限價單 Limit", true],
      ["市價單 Market", false],
      ["觸價單 Stop", false],
    ]);
    expect(
      screen.getByText(
        "限價單 Limit：在 Setup 的進場價掛限價單；市價單 Market：下一根 K 線開盤以市價進場；觸價單 Stop：在現價往交易方向一段距離的位置掛觸價單。",
      ),
    ).toBeTruthy();
  });

  test("shows an entry order it does not know by its code, without inventing an explanation", () => {
    renderFields({ options: { ...BACKTEST_OPTIONS, entry_orders: ["twap"] } });

    const group = screen.getByRole("group", { name: ENTRY_ORDER_LEGEND });
    expect(radios(ENTRY_ORDER_LEGEND)).toEqual([["twap", false]]);
    expect(group.querySelector("p")).toBeNull();
  });

  test("shows the errors of both choices", () => {
    renderFields({
      errors: { executionTimeframe: "請選擇撮合時間框架。", entryOrder: "請選擇進場方式。" },
    });

    const alerts = screen.getAllByRole("alert").map((alert) => alert.textContent);
    expect(alerts).toEqual(["請選擇撮合時間框架。", "請選擇進場方式。"]);
  });

  test("reports the timeframe and the entry order that were picked", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderFields({ onChange });

    await user.click(screen.getByRole("radio", { name: "1m" }));
    await user.click(screen.getByRole("radio", { name: "市價單 Market" }));

    expect(onChange.mock.calls).toEqual([[{ executionTimeframe: "1m" }], [{ entryOrder: "market" }]]);
  });
});
