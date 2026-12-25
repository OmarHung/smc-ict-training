import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  BTC_SYMBOL,
  CANDLES_START_MS,
  CLOSED_CANDLES,
  MARKET_SYMBOLS,
  UNSYNCED_SYMBOL,
} from "@/test/marketFixtures";

import { toCandleBar } from "./candleBars";
import {
  DEFAULT_CHART_TIMEFRAME,
  describeChart,
  formatBarTime,
  resolveSymbol,
  summarizeBars,
} from "./chartSummary";

const BARS = CLOSED_CANDLES.map(toCandleBar);

describe("resolveSymbol", () => {
  test("uses the first symbol the backend lists until one is chosen", () => {
    expect(resolveSymbol(MARKET_SYMBOLS, null)).toBe(BTC_SYMBOL);
  });

  test("uses the chosen symbol", () => {
    expect(resolveSymbol(MARKET_SYMBOLS, "okx:ETH-USDT-SWAP")).toBe(UNSYNCED_SYMBOL);
  });

  test("falls back to the first symbol when the chosen one is no longer listed", () => {
    expect(resolveSymbol(MARKET_SYMBOLS, "okx:GONE-USDT-SWAP")).toBe(BTC_SYMBOL);
  });

  test("has nothing to chart when the backend lists no symbols", () => {
    expect(resolveSymbol([], null)).toBeNull();
  });
});

describe("formatBarTime", () => {
  test("formats utc epoch seconds down to the minute and names the time zone", () => {
    expect(formatBarTime(CANDLES_START_MS / 1000)).toBe("2026-12-25 12:00 UTC");
  });
});

describe("summarizeBars", () => {
  test("states the count and the range worked out from the bars themselves", () => {
    expect(summarizeBars(BARS)).toBe(
      "已載入 3 根 K 線：2026-12-25 12:00 UTC → 2026-12-25 14:00 UTC。",
    );
  });

  test("says so when the series has no candles", () => {
    expect(summarizeBars([])).toBe("這個標的與時間框架還沒有 K 線資料。");
  });
});

describe("describeChart", () => {
  test("has a sentence for loading, for failure and for loaded data", () => {
    const error = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;
    const ready = { kind: "ready", data: BARS, refreshError: null } as const;

    expect(describeChart({ kind: "loading" })).toBe("正在載入 K 線…");
    expect(describeChart(error)).toBe("目前無法取得 K 線。");
    expect(describeChart(ready)).toBe(summarizeBars(BARS));
  });
});

describe("DEFAULT_CHART_TIMEFRAME", () => {
  test("opens the chart on the hourly timeframe", () => {
    expect(DEFAULT_CHART_TIMEFRAME).toBe("1H");
  });
});
