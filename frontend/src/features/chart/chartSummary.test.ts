import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { CANDLES_START_MS, CLOSED_CANDLES } from "@/test/marketFixtures";

import { toCandleBar } from "./candleBars";
import {
  DEFAULT_CHART_TIMEFRAME,
  describeChart,
  formatBarTime,
  summarizeBars,
} from "./chartSummary";

const BARS = CLOSED_CANDLES.map(toCandleBar);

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
