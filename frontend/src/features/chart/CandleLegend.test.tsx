// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { CLOSED_CANDLES, UNCLOSED_CANDLE } from "@/test/marketFixtures";

import { toCandleBar } from "./candleBars";
import { CandleLegend } from "./CandleLegend";

const BAR = toCandleBar(CLOSED_CANDLES[0]);

function legendEntries(): [string, string][] {
  return screen
    .getAllByRole("term")
    .map((term) => [term.textContent ?? "", term.nextElementSibling?.textContent ?? ""]);
}

describe("CandleLegend", () => {
  test("shows the time in utc and the values of the bar under the cursor", () => {
    render(<CandleLegend bar={BAR} isHovered pricePrecision={1} volumeUnit="BTC" />);

    expect(legendEntries()).toEqual([
      ["游標", "2026-12-25 12:00 UTC"],
      ["O", "49,000.0"],
      ["H", "49,030.0"],
      ["L", "48,980.0"],
      ["C", "49,005.0"],
      ["成交量", "100 BTC"],
    ]);
  });

  test("says it is showing the latest bar while the cursor is off the chart", () => {
    render(<CandleLegend bar={BAR} isHovered={false} pricePrecision={1} volumeUnit="BTC" />);

    expect(legendEntries()[0]).toEqual(["最新", "2026-12-25 12:00 UTC"]);
  });

  test("shows prices as the backend sent them when the tick size was never synced", () => {
    const bar = { ...BAR, open: 49000.25 };

    render(<CandleLegend bar={bar} isHovered pricePrecision={null} volumeUnit={null} />);

    expect(legendEntries()[1]).toEqual(["O", "49,000.25"]);
    expect(legendEntries()[5]).toEqual(["成交量", "100"]);
  });

  test("flags a bar that has not closed", () => {
    const { rerender } = render(
      <CandleLegend bar={BAR} isHovered pricePrecision={1} volumeUnit="BTC" />,
    );
    expect(screen.queryByText("未收盤")).toBeNull();

    rerender(
      <CandleLegend
        bar={toCandleBar(UNCLOSED_CANDLE)}
        isHovered
        pricePrecision={1}
        volumeUnit="BTC"
      />,
    );

    expect(screen.getByText("未收盤")).toBeTruthy();
  });
});
