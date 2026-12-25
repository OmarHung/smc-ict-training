import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { COVERAGE } from "@/test/marketFixtures";

import {
  countCandles,
  countSymbols,
  describeMarketData,
  sortCoverage,
  summarizeCoverage,
} from "./coverage";

describe("sortCoverage", () => {
  test("orders each symbol's timeframes from shortest to longest", () => {
    const sorted = sortCoverage(COVERAGE).map((row) => `${row.symbol} ${row.timeframe}`);

    expect(sorted).toEqual([
      "BTC-USDT-SWAP 15m",
      "BTC-USDT-SWAP 1H",
      "BTC-USDT-SWAP 1D",
      "ETH-USDT-SWAP 1H",
    ]);
  });

  test("leaves the list it was given untouched", () => {
    const original = COVERAGE.map((row) => row.timeframe);

    sortCoverage(COVERAGE);

    expect(COVERAGE.map((row) => row.timeframe)).toEqual(original);
  });
});

describe("coverage totals", () => {
  test("adds up the candles of every series", () => {
    expect(countCandles(COVERAGE)).toBe(34432 + 1090 + 26153 + 26152);
  });

  test("counts each symbol once however many timeframes it has", () => {
    expect(countSymbols(COVERAGE)).toBe(2);
  });

  test("counts the same code on two exchanges as two symbols", () => {
    const onAnotherExchange = { ...COVERAGE[0], exchange: "binance" };

    expect(countSymbols([COVERAGE[0], onAnotherExchange])).toBe(2);
  });
});

describe("summarizeCoverage", () => {
  test("states the totals worked out from the coverage itself", () => {
    expect(summarizeCoverage(COVERAGE)).toBe("2 個標的、4 組時間框架，共 87,827 根 K 線。");
  });

  test("says so when nothing has been collected", () => {
    expect(summarizeCoverage([])).toBe("資料庫裡還沒有任何 K 線。");
  });
});

describe("describeMarketData", () => {
  test("says it is reading while the first request is in flight", () => {
    expect(describeMarketData({ kind: "loading" })).toBe("正在讀取已收集的資料範圍…");
  });

  test("does not claim any totals when coverage cannot be read", () => {
    const view = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

    expect(describeMarketData(view)).toBe("目前無法取得資料覆蓋範圍，無法確認已收集的資料。");
  });

  test("summarises the coverage once it has loaded", () => {
    const view = { kind: "ready", data: COVERAGE, refreshError: null } as const;

    expect(describeMarketData(view)).toBe(summarizeCoverage(COVERAGE));
  });
});
