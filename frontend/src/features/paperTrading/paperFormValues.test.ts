import { describe, expect, test } from "vitest";

import { MARKET_SYMBOLS } from "@/test/marketFixtures";
import { PAPER_OPTIONS } from "@/test/paperFixtures";
import { CLASSIFICATION_MODEL_ID, MODELS, REGRESSION_MODEL_ID } from "@/test/trainingFixtures";

import {
  buildPaperStartRequest,
  initialPaperFormValues,
  parseMaxDays,
  toStrategyOptions,
  validatePaperForm,
  type PaperFormValues,
} from "./paperFormValues";

const BTC_KEY = "okx:BTC-USDT-SWAP";

/** 可以直接送出的表單內容：後端的預設值，加上名稱、一份定義與一個標的。 */
function validValues(patch: Partial<PaperFormValues> = {}): PaperFormValues {
  return {
    ...initialPaperFormValues(PAPER_OPTIONS),
    name: "paper-2026",
    definitions: ["order_block_retest_1h"],
    symbolKeys: [BTC_KEY],
    ...patch,
  };
}

function validate(patch: Partial<PaperFormValues> = {}) {
  return validatePaperForm(validValues(patch), PAPER_OPTIONS, MARKET_SYMBOLS, MODELS);
}

describe("toStrategyOptions", () => {
  test("uses paper trading's own limit on how many models one account may use", () => {
    const options = toStrategyOptions(PAPER_OPTIONS);

    expect(PAPER_OPTIONS.strategy.limits.max_ai_filters).toBeGreaterThan(1);
    expect(options.limits.max_ai_filters).toBe(1);
    expect(options.limits.max_symbols).toBe(PAPER_OPTIONS.strategy.limits.max_symbols);
    expect(options.definitions).toBe(PAPER_OPTIONS.strategy.definitions);
  });
});

describe("initialPaperFormValues", () => {
  test("starts from the backend defaults, with the default number of days and no time range", () => {
    const values = initialPaperFormValues(PAPER_OPTIONS);

    expect(values).toMatchObject({
      name: "",
      definitions: [],
      symbolKeys: [],
      maxDays: "30",
      executionTimeframe: "5m",
      takerFeePct: "0.05",
      initialEquity: "10000",
      aiFilters: [],
    });
    expect(values).not.toHaveProperty("start");
    expect(values).not.toHaveProperty("end");
  });
});

describe("parseMaxDays", () => {
  test("means the backend default when left blank", () => {
    expect(parseMaxDays("  ", PAPER_OPTIONS)).toBeNull();
  });

  test.each([
    ["1", 1],
    [" 45 ", 45],
    ["365", 365],
  ])("reads %s as a number of days", (text, days) => {
    expect(parseMaxDays(text, PAPER_OPTIONS)).toBe(days);
  });

  test.each(["0", "366", "1.5", "-3", "abc", "1e2"])("rejects %s", (text) => {
    expect(parseMaxDays(text, PAPER_OPTIONS)).toBeUndefined();
  });
});

describe("validatePaperForm", () => {
  test("accepts a filled-in form", () => {
    expect(validate()).toEqual({});
  });

  test("accepts a blank number of days", () => {
    expect(validate({ maxDays: "" })).toEqual({});
  });

  test("says which days are allowed when the number is out of range", () => {
    expect(validate({ maxDays: "400" })).toEqual({
      maxDays: "請輸入 1 到 365 之間的整數，或留白使用預設值。",
    });
  });

  test("asks for the paper trading name, not a backtest name", () => {
    expect(validate({ name: " " })).toEqual({ name: "請輸入模擬交易名稱。" });
  });

  test("uses paper trading wording for the rules it shares with backtests", () => {
    const errors = validate({ slippagePct: "0", spreadPct: "0", definitions: [], symbolKeys: [] });

    expect(errors).toEqual({
      definitions: "請至少選擇一份 Setup 定義。",
      symbols: "請至少選擇一個標的。",
      slippagePct: "滑價與點差不可以都是 0：模擬交易必須包含滑價。",
    });
  });

  test("allows only one model", () => {
    const errors = validate({
      aiFilters: [
        { key: "1", modelId: CLASSIFICATION_MODEL_ID, threshold: "0.55" },
        { key: "2", modelId: REGRESSION_MODEL_ID, threshold: "0.1" },
      ],
    });

    expect(Object.keys(errors)).toEqual(["aiFilters"]);
    expect(errors.aiFilters).toContain("1");
  });

  test("does not ask for a time range", () => {
    expect(validate()).not.toHaveProperty("start");
    expect(validate()).not.toHaveProperty("end");
  });
});

describe("buildPaperStartRequest", () => {
  test("sends the name, the strategy settings without a time range, and the number of days", () => {
    const request = buildPaperStartRequest(
      validValues({ name: " paper-2026 ", maxDays: "45" }),
      PAPER_OPTIONS,
      MARKET_SYMBOLS,
    );

    expect(request).toEqual({
      name: "paper-2026",
      max_days: 45,
      spec: {
        exchange: "okx",
        symbols: ["BTC-USDT-SWAP"],
        definitions: ["order_block_retest_1h"],
        execution: {
          timeframe: "5m",
          entry_order: "limit",
          maker_fee_pct: 0.02,
          taker_fee_pct: 0.05,
          slippage_pct: 0.02,
          spread_pct: 0.01,
        },
        account: {
          initial_equity: 10000,
          leverage: 3,
          sizing: { method: "fixed_fractional", risk_pct: 1 },
        },
        risk: {
          max_leverage: 5,
          max_daily_loss_pct: 3,
          max_drawdown_pct: 20,
          max_open_positions: 3,
          max_total_exposure_pct: 300,
          max_consecutive_losses: 4,
        },
      },
    });
    expect(request.spec).not.toHaveProperty("start");
    expect(request.spec).not.toHaveProperty("end");
  });

  test("leaves max_days out so the backend uses its default when the field is blank", () => {
    const request = buildPaperStartRequest(validValues({ maxDays: "" }), PAPER_OPTIONS, MARKET_SYMBOLS);

    expect(request).not.toHaveProperty("max_days");
  });

  test("sends the one model filter with a numeric threshold", () => {
    const values = validValues({
      aiFilters: [{ key: "1", modelId: CLASSIFICATION_MODEL_ID, threshold: "0.55" }],
    });

    const { spec } = buildPaperStartRequest(values, PAPER_OPTIONS, MARKET_SYMBOLS);

    expect(spec.ai_filters).toEqual([{ model_id: CLASSIFICATION_MODEL_ID, threshold: 0.55 }]);
  });

  test("refuses to build a request from a number of days that did not pass validation", () => {
    const build = () =>
      buildPaperStartRequest(validValues({ maxDays: "0" }), PAPER_OPTIONS, MARKET_SYMBOLS);

    expect(build).toThrow("最多幾天沒有通過檢查，無法建立模擬交易請求。");
  });
});
