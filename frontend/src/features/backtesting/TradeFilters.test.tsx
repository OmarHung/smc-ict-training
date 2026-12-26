// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { RULE_DETAIL } from "@/test/backtestFixtures";

import { TradeFilters } from "./TradeFilters";
import { EMPTY_TRADE_FILTERS, type TradeFilterValues } from "./tradeQuery";

const DEFINITIONS = ["ote_entry_1h", "silver_bullet_5m"];

function renderFilters(filters: TradeFilterValues = EMPTY_TRADE_FILTERS) {
  const onChange = vi.fn();
  render(
    <TradeFilters
      definitions={DEFINITIONS}
      filters={filters}
      onChange={onChange}
      symbols={RULE_DETAIL.symbols}
    />,
  );
  return onChange;
}

function optionsOf(label: string): (string | null)[] {
  return Array.from(screen.getByLabelText<HTMLSelectElement>(label).options).map(
    (option) => option.textContent,
  );
}

describe("TradeFilters", () => {
  test("offers the symbols and setup definitions of this backtest", () => {
    renderFilters();

    expect(optionsOf("標的")).toEqual(["全部", "BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(optionsOf("Setup 定義")).toEqual(["全部", "ote_entry_1h", "silver_bullet_5m"]);
  });

  test("offers both directions, every exit reason and both outcomes", () => {
    renderFilters();

    expect(optionsOf("方向")).toEqual(["全部", "做多 Long", "做空 Short"]);
    expect(optionsOf("出場原因")).toEqual([
      "全部",
      "停損 Stop loss",
      "保本停損 Break-even stop",
      "移動停損 Trailing stop",
      "停利 Take profit",
      "分批停利 Partial target",
      "持有到期 Time limit",
      "回測結束 End of backtest",
    ]);
    expect(optionsOf("損益")).toEqual(["全部", "獲利", "虧損"]);
  });

  test("starts with nothing filtered", () => {
    renderFilters();

    const values = ["標的", "方向", "Setup 定義", "出場原因", "損益"].map(
      (label) => screen.getByLabelText<HTMLSelectElement>(label).value,
    );
    expect(values).toEqual(["", "", "", "", ""]);
  });

  test("shows the filters that are in effect", () => {
    renderFilters({
      symbol: "ETH-USDT-SWAP",
      direction: "short",
      definition: "ote_entry_1h",
      exitReason: "time_limit",
      outcome: "win",
    });

    const values = ["標的", "方向", "Setup 定義", "出場原因", "損益"].map(
      (label) => screen.getByLabelText<HTMLSelectElement>(label).value,
    );
    expect(values).toEqual(["ETH-USDT-SWAP", "short", "ote_entry_1h", "time_limit", "win"]);
  });

  test.each([
    ["標的", "ETH-USDT-SWAP", { symbol: "ETH-USDT-SWAP" }],
    ["方向", "short", { direction: "short" }],
    ["Setup 定義", "silver_bullet_5m", { definition: "silver_bullet_5m" }],
    ["出場原因", "stop_loss", { exitReason: "stop_loss" }],
    ["損益", "loss", { outcome: "loss" }],
  ])("reports only the %s filter when it is picked", async (label, value, patch) => {
    const user = userEvent.setup();
    const onChange = renderFilters();

    await user.selectOptions(screen.getByLabelText(label), value);

    expect(onChange).toHaveBeenCalledExactlyOnceWith(patch);
  });

  test("clears a filter when 全部 is picked again", async () => {
    const user = userEvent.setup();
    const onChange = renderFilters({ ...EMPTY_TRADE_FILTERS, outcome: "win" });

    await user.selectOptions(screen.getByLabelText("損益"), "");

    expect(onChange).toHaveBeenCalledExactlyOnceWith({ outcome: "" });
  });
});
