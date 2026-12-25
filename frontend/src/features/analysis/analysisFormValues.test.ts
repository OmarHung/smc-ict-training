import { describe, expect, test } from "vitest";

import { MARKET_SYMBOLS } from "@/test/marketFixtures";

import {
  buildAnalysisRequest,
  INITIAL_ANALYSIS_FORM_VALUES,
  parseConfigInput,
  validateAnalysisForm,
  type AnalysisFormValues,
} from "./analysisFormValues";

const BTC_KEY = "okx:BTC-USDT-SWAP";

/** 可以送出的最小內容：BTC-USDT-SWAP 的 1H，沒有範圍也沒有進階設定。 */
const MINIMAL: AnalysisFormValues = {
  ...INITIAL_ANALYSIS_FORM_VALUES,
  symbolKey: BTC_KEY,
  timeframes: ["1H"],
};

describe("INITIAL_ANALYSIS_FORM_VALUES", () => {
  test("starts with nothing chosen and nothing overridden", () => {
    expect(INITIAL_ANALYSIS_FORM_VALUES).toEqual({
      symbolKey: null,
      timeframes: [],
      start: "",
      end: "",
      config: "",
    });
  });
});

describe("parseConfigInput", () => {
  test.each(["", "   \n  "])("treats %j as no overrides", (text) => {
    expect(parseConfigInput(text)).toEqual({ kind: "empty" });
  });

  test("reads a json object with only the parameters to change", () => {
    expect(parseConfigInput('{ "swing": { "external_left": 8 } }')).toEqual({
      kind: "valid",
      config: { swing: { external_left: 8 } },
    });
  });

  test("accepts an empty object", () => {
    expect(parseConfigInput("{}")).toEqual({ kind: "valid", config: {} });
  });

  test.each([
    ["an array", "[1, 2]"],
    ["null", "null"],
    ["a number", "42"],
    ["a string", '"swing"'],
    ["a boolean", "true"],
  ])("refuses %s because the backend expects an object", (_label, text) => {
    expect(parseConfigInput(text)).toEqual({
      kind: "invalid",
      message: "進階設定必須是 JSON 物件，例如 { \"swing\": { \"external_left\": 8 } }。",
    });
  });

  test.each(["{ swing: 1 }", '{ "swing": ', "swing=1"])(
    "refuses %j because it is not json",
    (text) => {
      const result = parseConfigInput(text);

      expect(result.kind).toBe("invalid");
      expect(result.kind === "invalid" && result.message).toMatch(/^進階設定不是合法的 JSON/);
    },
  );
});

describe("validateAnalysisForm", () => {
  test("accepts a symbol with one timeframe and nothing else", () => {
    expect(validateAnalysisForm(MINIMAL, MARKET_SYMBOLS)).toEqual({});
  });

  test("asks for a symbol and a timeframe before anything is chosen", () => {
    expect(validateAnalysisForm(INITIAL_ANALYSIS_FORM_VALUES, MARKET_SYMBOLS)).toEqual({
      symbol: "請選擇一個標的。",
      timeframes: "請至少選擇一個時間框架。",
    });
  });

  test("refuses a symbol the backend no longer lists", () => {
    const values = { ...MINIMAL, symbolKey: "okx:DOGE-USDT-SWAP" };

    expect(validateAnalysisForm(values, MARKET_SYMBOLS)).toEqual({ symbol: "請選擇一個標的。" });
  });

  test("accepts a range with only a start or only an end", () => {
    expect(validateAnalysisForm({ ...MINIMAL, start: "2026-11-01T00:00" }, MARKET_SYMBOLS)).toEqual(
      {},
    );
    expect(validateAnalysisForm({ ...MINIMAL, end: "2026-12-01T00:00" }, MARKET_SYMBOLS)).toEqual(
      {},
    );
  });

  test("refuses an end that is not after the start", () => {
    const values = { ...MINIMAL, start: "2026-12-01T00:00", end: "2026-12-01T00:00" };

    expect(validateAnalysisForm(values, MARKET_SYMBOLS)).toEqual({
      end: "結束時間必須晚於開始時間。",
    });
  });

  test.each([
    ["start", { start: "2026-11-01" }, { start: "開始時間的格式不正確。" }],
    ["end", { end: "yesterday" }, { end: "結束時間的格式不正確。" }],
  ])("refuses a %s that is not a date and time", (_label, patch, expected) => {
    expect(validateAnalysisForm({ ...MINIMAL, ...patch }, MARKET_SYMBOLS)).toEqual(expected);
  });

  test("reports why the advanced settings cannot be sent", () => {
    const errors = validateAnalysisForm({ ...MINIMAL, config: "[]" }, MARKET_SYMBOLS);

    expect(errors).toEqual({
      config: "進階設定必須是 JSON 物件，例如 { \"swing\": { \"external_left\": 8 } }。",
    });
  });
});

describe("buildAnalysisRequest", () => {
  test("sends only the symbol and timeframes when nothing else is filled in", () => {
    expect(buildAnalysisRequest(MINIMAL, MARKET_SYMBOLS)).toEqual({
      exchange: "okx",
      symbol: "BTC-USDT-SWAP",
      timeframes: ["1H"],
    });
  });

  test("orders the timeframes from short to long regardless of the order they were ticked", () => {
    const values = { ...MINIMAL, timeframes: ["1D", "15m", "4H"] as const };

    expect(buildAnalysisRequest(values, MARKET_SYMBOLS).timeframes).toEqual(["15m", "4H", "1D"]);
  });

  test("sends the range as utc and the overrides as an object", () => {
    const values: AnalysisFormValues = {
      ...MINIMAL,
      start: "2026-11-01T00:00",
      end: "2026-12-01T00:00",
      config: '{ "swing": { "external_left": 8, "external_right": 8 } }',
    };

    expect(buildAnalysisRequest(values, MARKET_SYMBOLS)).toEqual({
      exchange: "okx",
      symbol: "BTC-USDT-SWAP",
      timeframes: ["1H"],
      start: "2026-11-01T00:00:00Z",
      end: "2026-12-01T00:00:00Z",
      config: { swing: { external_left: 8, external_right: 8 } },
    });
  });

  test("refuses to build a request for a symbol that is not listed", () => {
    expect(() => buildAnalysisRequest({ ...MINIMAL, symbolKey: null }, MARKET_SYMBOLS)).toThrow(
      "沒有選擇標的",
    );
  });
});
