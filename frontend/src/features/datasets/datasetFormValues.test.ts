import { describe, expect, test } from "vitest";

import { SETUP_DEFINITIONS } from "@/test/datasetFixtures";
import { BTC_SYMBOL, MARKET_SYMBOLS } from "@/test/marketFixtures";
import type { MarketSymbol } from "@/types/market";

import {
  ADVANCED_FIELDS,
  buildDatasetRequest,
  INITIAL_DATASET_FORM_VALUES,
  MAX_DEFINITIONS_PER_DATASET,
  MAX_SYMBOLS_PER_DATASET,
  validateDatasetForm,
  type DatasetFormValues,
} from "./datasetFormValues";

const BTC_KEY = "okx:BTC-USDT-SWAP";
const ETH_KEY = "okx:ETH-USDT-SWAP";

/** 可以送出的最小內容：一個標的、一份定義、一段範圍，進階設定全部留白。 */
const MINIMAL: DatasetFormValues = {
  ...INITIAL_DATASET_FORM_VALUES,
  name: "btc-eth-2026",
  symbolKeys: [BTC_KEY],
  start: "2026-06-01T00:00",
  end: "2026-12-26T00:00",
  definitions: ["order_block_retest_1h"],
};

function validate(patch: Partial<DatasetFormValues>, symbols = MARKET_SYMBOLS) {
  return validateDatasetForm({ ...MINIMAL, ...patch }, symbols);
}

function build(patch: Partial<DatasetFormValues>) {
  return buildDatasetRequest({ ...MINIMAL, ...patch }, MARKET_SYMBOLS, SETUP_DEFINITIONS);
}

describe("INITIAL_DATASET_FORM_VALUES", () => {
  test("starts with nothing typed, nothing chosen and nothing overridden", () => {
    expect(INITIAL_DATASET_FORM_VALUES).toEqual({
      name: "",
      description: "",
      symbolKeys: [],
      start: "",
      end: "",
      definitions: [],
      warmupDays: "",
      maxHoldingBars: "",
      embargoHours: "",
      walkForwardFolds: "",
    });
  });
});

describe("ADVANCED_FIELDS", () => {
  test("offers exactly the four recipe parameters, each with the backend's default and range", () => {
    expect(
      ADVANCED_FIELDS.map(({ field, defaultValue, min, max, isInteger }) => [
        field,
        defaultValue,
        min,
        max,
        isInteger,
      ]),
    ).toEqual([
      ["warmupDays", 90, 0, 730, true],
      ["maxHoldingBars", 96, 1, 10_000, true],
      ["embargoHours", 24, 0, 720, false],
      ["walkForwardFolds", 0, 0, 20, true],
    ]);
  });
});

describe("validateDatasetForm", () => {
  test("accepts a name, one symbol, a range and one definition", () => {
    expect(validate({})).toEqual({});
  });

  test("points out everything that is missing on an untouched form", () => {
    expect(validateDatasetForm(INITIAL_DATASET_FORM_VALUES, MARKET_SYMBOLS)).toEqual({
      name: "請輸入資料集名稱。",
      symbols: "請至少選擇一個標的。",
      start: "請輸入開始時間。",
      end: "請輸入結束時間。",
      definitions: "請至少選擇一份 Setup 定義。",
    });
  });

  test.each(["btc eth", "-btc", "btc/eth", "資料集", "a".repeat(65)])(
    "refuses the name %j because the backend would",
    (name) => {
      expect(validate({ name })).toEqual({
        name: "名稱只能使用英文字母、數字、底線、句點與連字號，以英文字母或數字開頭，最多 64 個字元。",
      });
    },
  );

  test.each(["b", "BTC_eth.2026-v1", "a".repeat(64), "  btc-eth-2026  "])(
    "accepts the name %j",
    (name) => {
      expect(validate({ name })).toEqual({});
    },
  );

  test("refuses a description longer than the backend stores", () => {
    expect(validate({ description: "述".repeat(2001) })).toEqual({
      description: "說明最多 2,000 個字元。",
    });
    expect(validate({ description: "述".repeat(2000) })).toEqual({});
  });

  test("ignores a chosen symbol the backend no longer lists", () => {
    expect(validate({ symbolKeys: ["okx:GONE-USDT-SWAP"] })).toEqual({
      symbols: "請至少選擇一個標的。",
    });
  });

  test("refuses more symbols than one dataset may hold", () => {
    const many: MarketSymbol[] = Array.from({ length: MAX_SYMBOLS_PER_DATASET + 1 }, (_, index) => ({
      ...BTC_SYMBOL,
      symbol: `COIN${index}-USDT-SWAP`,
    }));

    const errors = validate({ symbolKeys: many.map((symbol) => `okx:${symbol.symbol}`) }, many);

    expect(errors).toEqual({ symbols: "一個資料集最多 10 個標的。" });
  });

  test("refuses symbols from two exchanges, because a dataset belongs to one", () => {
    const other: MarketSymbol = { ...BTC_SYMBOL, exchange: "binance" };

    const errors = validate({ symbolKeys: [BTC_KEY, "binance:BTC-USDT-SWAP"] }, [BTC_SYMBOL, other]);

    expect(errors).toEqual({ symbols: "一個資料集只能包含同一個交易所的標的。" });
  });

  test("points out only the end of the range that is missing", () => {
    expect(validate({ start: "" })).toEqual({ start: "請輸入開始時間。" });
    expect(validate({ end: "" })).toEqual({ end: "請輸入結束時間。" });
  });

  test("refuses a range that ends before it starts", () => {
    expect(validate({ start: "2026-12-26T00:00", end: "2026-06-01T00:00" })).toEqual({
      end: "結束時間必須晚於開始時間。",
    });
  });

  test("refuses more definitions than one dataset may hold", () => {
    const names = Array.from({ length: MAX_DEFINITIONS_PER_DATASET + 1 }, (_, index) => `d${index}`);

    expect(validate({ definitions: names })).toEqual({
      definitions: "一個資料集最多 12 份 Setup 定義。",
    });
  });

  test.each([
    ["warmupDays", "731", "請輸入 0 到 730 之間的整數，或留白使用預設值。"],
    ["warmupDays", "1.5", "請輸入 0 到 730 之間的整數，或留白使用預設值。"],
    ["warmupDays", "-1", "請輸入 0 到 730 之間的整數，或留白使用預設值。"],
    ["maxHoldingBars", "0", "請輸入 1 到 10,000 之間的整數，或留白使用預設值。"],
    ["maxHoldingBars", "abc", "請輸入 1 到 10,000 之間的整數，或留白使用預設值。"],
    ["embargoHours", "721", "請輸入 0 到 720 之間的數值，或留白使用預設值。"],
    ["embargoHours", "Infinity", "請輸入 0 到 720 之間的數值，或留白使用預設值。"],
    ["walkForwardFolds", "21", "請輸入 0 到 20 之間的整數，或留白使用預設值。"],
  ] as const)("refuses %s = %j", (field, text, message) => {
    expect(validate({ [field]: text })).toEqual({ [field]: message });
  });

  test.each([
    ["warmupDays", "0"],
    ["warmupDays", " 730 "],
    ["maxHoldingBars", "10000"],
    ["embargoHours", "12.5"],
    ["walkForwardFolds", "20"],
    ["walkForwardFolds", "   "],
  ] as const)("accepts %s = %j", (field, text) => {
    expect(validate({ [field]: text })).toEqual({});
  });
});

describe("buildDatasetRequest", () => {
  test("sends only what was filled in, leaving every default to the backend", () => {
    expect(build({})).toEqual({
      name: "btc-eth-2026",
      recipe: {
        exchange: "okx",
        symbols: ["BTC-USDT-SWAP"],
        start: "2026-06-01T00:00:00Z",
        end: "2026-12-26T00:00:00Z",
        definitions: ["order_block_retest_1h"],
      },
    });
  });

  test("does not mention the fields that were left blank at all", () => {
    const request = build({});

    expect(Object.keys(request)).toEqual(["name", "recipe"]);
    expect(Object.keys(request.recipe)).toEqual([
      "exchange",
      "symbols",
      "start",
      "end",
      "definitions",
    ]);
  });

  test("trims the name and the description", () => {
    const request = build({ name: "  btc-eth-2026 ", description: "  兩個商品的 Order Block  " });

    expect(request.name).toBe("btc-eth-2026");
    expect(request.description).toBe("兩個商品的 Order Block");
  });

  test("lists symbols and definitions in the backend's order, whatever order they were ticked in", () => {
    const request = build({
      symbolKeys: [ETH_KEY, BTC_KEY],
      definitions: ["sweep_mss_fvg_15m", "order_block_retest_1h"],
    });

    expect(request.recipe.symbols).toEqual(["BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(request.recipe.definitions).toEqual(["order_block_retest_1h", "sweep_mss_fvg_15m"]);
  });

  test("sends the advanced settings as numbers, each in its own section of the recipe", () => {
    const request = build({
      warmupDays: "120",
      maxHoldingBars: " 48 ",
      embargoHours: "12.5",
      walkForwardFolds: "5",
    });

    expect(request.recipe).toMatchObject({
      warmup_days: 120,
      label: { max_holding_bars: 48 },
      split: { embargo_hours: 12.5, walk_forward_folds: 5 },
    });
  });

  test("sends only the split parameter that was filled in", () => {
    const request = build({ walkForwardFolds: "0" });

    expect(request.recipe.split).toEqual({ walk_forward_folds: 0 });
    expect("label" in request.recipe).toBe(false);
    expect("warmup_days" in request.recipe).toBe(false);
  });

  test("refuses to build a request without a range, which validation should have caught", () => {
    expect(() => build({ start: "" })).toThrow("沒有完整的時間範圍，無法建立資料集請求。");
  });
});
