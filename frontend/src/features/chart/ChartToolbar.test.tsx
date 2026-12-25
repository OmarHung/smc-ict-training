// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { BTC_SYMBOL, MARKET_SYMBOLS } from "@/test/marketFixtures";
import type { MarketSymbol } from "@/types/market";

import { ChartToolbar } from "./ChartToolbar";

function setup(includeUnclosed = false, symbols: readonly MarketSymbol[] = MARKET_SYMBOLS) {
  const handlers = {
    onSymbolChange: vi.fn(),
    onTimeframeChange: vi.fn(),
    onIncludeUnclosedChange: vi.fn(),
  };
  render(
    <ChartToolbar
      includeUnclosed={includeUnclosed}
      selectedSymbolKey="okx:BTC-USDT-SWAP"
      symbols={symbols}
      timeframe="1H"
      {...handlers}
    />,
  );

  return handlers;
}

describe("ChartToolbar", () => {
  test("offers the symbols the backend lists and shows the current choice", () => {
    setup();

    const select = screen.getByRole<HTMLSelectElement>("combobox", { name: "標的" });
    const options = within(select).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(select.value).toBe("okx:BTC-USDT-SWAP");
  });

  test("reports the symbol that was picked", async () => {
    const user = userEvent.setup();
    const { onSymbolChange } = setup();

    await user.selectOptions(screen.getByRole("combobox", { name: "標的" }), "ETH-USDT-SWAP");

    expect(onSymbolChange).toHaveBeenCalledExactlyOnceWith("okx:ETH-USDT-SWAP");
  });

  test("offers every timeframe and marks the current one", () => {
    setup();

    const radios = screen.getAllByRole<HTMLInputElement>("radio");
    expect(radios.map((radio) => radio.value)).toEqual(["1m", "5m", "15m", "1H", "4H", "1D"]);
    expect(radios.filter((radio) => radio.checked).map((radio) => radio.value)).toEqual(["1H"]);
  });

  test("reports the timeframe that was picked", async () => {
    const user = userEvent.setup();
    const { onTimeframeChange } = setup();

    await user.click(screen.getByRole("radio", { name: "4H" }));

    expect(onTimeframeChange).toHaveBeenCalledExactlyOnceWith("4H");
  });

  test("leaves unclosed candles off by default and says so", () => {
    setup();

    const toggle = screen.getByRole<HTMLInputElement>("checkbox", { name: "顯示尚未收盤的 K 線" });
    expect(toggle.checked).toBe(false);
    expect(screen.getByText("預設只顯示已收盤的 K 線。")).toBeTruthy();
  });

  test.each([
    [false, true],
    [true, false],
  ])("flips the unclosed toggle from %s to %s", async (current, next) => {
    const user = userEvent.setup();
    const { onIncludeUnclosedChange } = setup(current);

    await user.click(screen.getByRole("checkbox", { name: "顯示尚未收盤的 K 線" }));

    expect(onIncludeUnclosedChange).toHaveBeenCalledExactlyOnceWith(next);
  });

  test("adds the exchange to the options when symbols come from more than one", () => {
    setup(false, [BTC_SYMBOL, { ...BTC_SYMBOL, exchange: "binance" }]);

    expect(screen.getByRole("option", { name: "BTC-USDT-SWAP · binance" })).toBeTruthy();
  });
});
