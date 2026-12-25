import { describe, expect, test } from "vitest";

import { BTC_SYMBOL, MARKET_SYMBOLS, UNSYNCED_SYMBOL } from "@/test/marketFixtures";
import type { MarketSymbol } from "@/types/market";

import {
  buildSyncRequest,
  hasErrors,
  INITIAL_SYNC_FORM_VALUES,
  MAX_SYMBOLS_PER_REQUEST,
  needsTimeframes,
  parseUtcInput,
  toggleItem,
  validateSyncForm,
  type SyncFormValues,
} from "./syncFormValues";

const BTC_KEY = "okx:BTC-USDT-SWAP";
const ETH_KEY = "okx:ETH-USDT-SWAP";

/** 可以送出的增量同步：BTC-USDT-SWAP 的 1H K 線。 */
const INCREMENTAL: SyncFormValues = {
  ...INITIAL_SYNC_FORM_VALUES,
  symbolKeys: [BTC_KEY],
  timeframes: ["1H"],
};

const BACKFILL: SyncFormValues = {
  ...INCREMENTAL,
  mode: "backfill",
  start: "2026-11-01T00:00",
  end: "2026-12-01T00:00",
};

describe("INITIAL_SYNC_FORM_VALUES", () => {
  test("starts with candles in incremental mode and nothing else chosen", () => {
    expect(INITIAL_SYNC_FORM_VALUES).toEqual({
      symbolKeys: [],
      dataTypes: ["candles"],
      timeframes: [],
      mode: "incremental",
      start: "",
      end: "",
    });
  });
});

describe("toggleItem", () => {
  test("adds an item that is not selected", () => {
    expect(toggleItem(["1H"], "4H")).toEqual(["1H", "4H"]);
  });

  test("removes an item that is selected", () => {
    expect(toggleItem(["1H", "4H"], "1H")).toEqual(["4H"]);
  });

  test("leaves the current selection untouched", () => {
    const selected = ["1H"];

    toggleItem(selected, "4H");

    expect(selected).toEqual(["1H"]);
  });
});

describe("parseUtcInput", () => {
  test("reads a datetime-local value as utc", () => {
    expect(parseUtcInput("2026-11-01T00:00")).toBe("2026-11-01T00:00:00Z");
  });

  test("keeps the seconds some browsers include", () => {
    expect(parseUtcInput("2026-11-01T08:30:15")).toBe("2026-11-01T08:30:15Z");
  });

  test.each(["", "2026-11-01", "2026-13-01T00:00", "yesterday", "2026-11-01T00:00Z"])(
    "returns null for %j",
    (value) => {
      expect(parseUtcInput(value)).toBeNull();
    },
  );
});

describe("needsTimeframes", () => {
  test("is true while candles are among the data types", () => {
    expect(needsTimeframes(INCREMENTAL)).toBe(true);
  });

  test("is false when only snapshots are requested", () => {
    expect(needsTimeframes({ ...INCREMENTAL, dataTypes: ["instrument", "funding_rate"] })).toBe(
      false,
    );
  });
});

describe("validateSyncForm", () => {
  test("accepts a complete incremental request", () => {
    expect(validateSyncForm(INCREMENTAL, MARKET_SYMBOLS)).toEqual({});
  });

  test("does not ask an incremental sync for a time range", () => {
    const errors = validateSyncForm({ ...INCREMENTAL, start: "", end: "" }, MARKET_SYMBOLS);

    expect(errors.start).toBeUndefined();
    expect(errors.end).toBeUndefined();
  });

  test("asks for a symbol, a data type and a timeframe when none is chosen", () => {
    const empty: SyncFormValues = { ...INITIAL_SYNC_FORM_VALUES, dataTypes: [] };

    expect(validateSyncForm(empty, MARKET_SYMBOLS)).toEqual({
      symbols: "請至少選擇一個標的。",
      dataTypes: "請至少選擇一種資料類型。",
    });
    expect(validateSyncForm(INITIAL_SYNC_FORM_VALUES, MARKET_SYMBOLS).timeframes).toBe(
      "同步 K 線時請至少選擇一個時間框架。",
    );
  });

  test("does not ask for a timeframe when candles are not requested", () => {
    const values: SyncFormValues = { ...INCREMENTAL, dataTypes: ["instrument"], timeframes: [] };

    expect(validateSyncForm(values, MARKET_SYMBOLS)).toEqual({});
  });

  test("ignores a selected symbol the backend no longer lists", () => {
    const values: SyncFormValues = { ...INCREMENTAL, symbolKeys: ["okx:GONE-USDT-SWAP"] };

    expect(validateSyncForm(values, MARKET_SYMBOLS).symbols).toBe("請至少選擇一個標的。");
  });

  test("refuses more symbols than the backend accepts in one request", () => {
    const many: MarketSymbol[] = Array.from({ length: MAX_SYMBOLS_PER_REQUEST + 1 }, (_, index) => ({
      ...BTC_SYMBOL,
      symbol: `COIN${index}-USDT-SWAP`,
    }));
    const values: SyncFormValues = {
      ...INCREMENTAL,
      symbolKeys: many.map((symbol) => `okx:${symbol.symbol}`),
    };

    expect(validateSyncForm(values, many).symbols).toBe("一次最多同步 20 個標的。");
  });

  test("refuses symbols from two exchanges in one request", () => {
    const onAnotherExchange: MarketSymbol = { ...BTC_SYMBOL, exchange: "binance" };
    const values: SyncFormValues = {
      ...INCREMENTAL,
      symbolKeys: [BTC_KEY, "binance:BTC-USDT-SWAP"],
    };

    expect(validateSyncForm(values, [BTC_SYMBOL, onAnotherExchange]).symbols).toBe(
      "一次只能同步同一個交易所的標的。",
    );
  });

  test("accepts a backfill with a start before its end", () => {
    expect(validateSyncForm(BACKFILL, MARKET_SYMBOLS)).toEqual({});
  });

  test.each([
    ["no start", { start: "" }, { start: "回補需要開始時間。" }],
    ["no end", { end: "" }, { end: "回補需要結束時間。" }],
    [
      "neither a start nor an end",
      { start: "", end: "" },
      { start: "回補需要開始時間。", end: "回補需要結束時間。" },
    ],
    [
      "an end before the start",
      { end: "2026-10-01T00:00" },
      { end: "結束時間必須晚於開始時間。" },
    ],
    [
      "an end equal to the start",
      { end: "2026-11-01T00:00" },
      { end: "結束時間必須晚於開始時間。" },
    ],
  ])("refuses a backfill with %s", (_label, patch, expected) => {
    expect(validateSyncForm({ ...BACKFILL, ...patch }, MARKET_SYMBOLS)).toEqual(expected);
  });
});

describe("hasErrors", () => {
  test("is false for an empty result and true once a field has a message", () => {
    expect(hasErrors({})).toBe(false);
    expect(hasErrors({ symbols: "請至少選擇一個標的。" })).toBe(true);
  });
});

describe("buildSyncRequest", () => {
  test("builds an incremental request without a time range", () => {
    expect(buildSyncRequest(INCREMENTAL, MARKET_SYMBOLS)).toEqual({
      exchange: "okx",
      symbols: ["BTC-USDT-SWAP"],
      timeframes: ["1H"],
      data_types: ["candles"],
      mode: "incremental",
    });
  });

  test("never sends a start for incremental, even one left over from backfill mode", () => {
    const switchedBack: SyncFormValues = { ...BACKFILL, mode: "incremental" };

    const request = buildSyncRequest(switchedBack, MARKET_SYMBOLS);

    expect(request).not.toHaveProperty("start");
    expect(request).not.toHaveProperty("end");
    expect(JSON.stringify(request)).not.toContain("2026-11-01");
  });

  test("sends the range of a backfill as utc timestamps", () => {
    expect(buildSyncRequest(BACKFILL, MARKET_SYMBOLS)).toMatchObject({
      mode: "backfill",
      start: "2026-11-01T00:00:00Z",
      end: "2026-12-01T00:00:00Z",
    });
  });

  test("orders data types and timeframes the same way whatever the click order", () => {
    const values: SyncFormValues = {
      ...INCREMENTAL,
      symbolKeys: [ETH_KEY, BTC_KEY],
      dataTypes: ["order_book", "candles", "instrument"],
      timeframes: ["1D", "5m", "1H"],
    };

    expect(buildSyncRequest(values, MARKET_SYMBOLS)).toMatchObject({
      symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
      data_types: ["candles", "instrument", "order_book"],
      timeframes: ["5m", "1H", "1D"],
    });
  });

  test("sends no timeframes when candles are not requested", () => {
    const values: SyncFormValues = { ...INCREMENTAL, dataTypes: ["instrument"] };

    expect(buildSyncRequest(values, MARKET_SYMBOLS).timeframes).toEqual([]);
  });

  test("takes the exchange from the selected symbol, not from a default", () => {
    const onAnotherExchange: MarketSymbol = { ...UNSYNCED_SYMBOL, exchange: "binance" };
    const values: SyncFormValues = { ...INCREMENTAL, symbolKeys: ["binance:ETH-USDT-SWAP"] };

    expect(buildSyncRequest(values, [BTC_SYMBOL, onAnotherExchange]).exchange).toBe("binance");
  });
});
