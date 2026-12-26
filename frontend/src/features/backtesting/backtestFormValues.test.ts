import { describe, expect, test } from "vitest";

import { BACKTEST_OPTIONS } from "@/test/backtestFixtures";
import { BTC_SYMBOL, MARKET_SYMBOLS, UNSYNCED_SYMBOL } from "@/test/marketFixtures";
import {
  CLASSIFICATION_MODEL_ID,
  MODELS,
  REGRESSION_MODEL_ID,
} from "@/test/trainingFixtures";
import type { BacktestOptions } from "@/types/backtest";
import type { MarketSymbol } from "@/types/market";

import {
  buildBacktestRequest,
  findSmallestDefinition,
  initialBacktestFormValues,
  validateBacktestForm,
  type BacktestFormValues,
} from "./backtestFormValues";

const BTC_KEY = "okx:BTC-USDT-SWAP";
const ETH_KEY = "okx:ETH-USDT-SWAP";

/** 另一個交易所的同一個標的，用來檢查「只能有一個交易所」。 */
const OTHER_EXCHANGE_SYMBOL: MarketSymbol = { ...BTC_SYMBOL, exchange: "binance" };

/** 可以直接送出的表單內容：後端的預設值，加上名稱、一份定義、一個標的與時間範圍。 */
function validValues(patch: Partial<BacktestFormValues> = {}): BacktestFormValues {
  return {
    ...initialBacktestFormValues(BACKTEST_OPTIONS),
    name: "rule-2026",
    definitions: ["order_block_retest_1h"],
    symbolKeys: [BTC_KEY],
    start: "2026-01-01T00:00",
    end: "2026-06-01T00:00",
    ...patch,
  };
}

function validate(
  patch: Partial<BacktestFormValues> = {},
  options: BacktestOptions = BACKTEST_OPTIONS,
  symbols: readonly MarketSymbol[] = MARKET_SYMBOLS,
) {
  return validateBacktestForm(validValues(patch), options, symbols, MODELS);
}

function withLimits(limits: Partial<BacktestOptions["limits"]>): BacktestOptions {
  return { ...BACKTEST_OPTIONS, limits: { ...BACKTEST_OPTIONS.limits, ...limits } };
}

describe("initialBacktestFormValues", () => {
  test("starts with nothing chosen and every number taken from the backend defaults", () => {
    expect(initialBacktestFormValues(BACKTEST_OPTIONS)).toEqual({
      name: "",
      definitions: [],
      symbolKeys: [],
      start: "",
      end: "",
      executionTimeframe: "5m",
      entryOrder: "limit",
      makerFeePct: "0.02",
      takerFeePct: "0.05",
      slippagePct: "0.02",
      spreadPct: "0.01",
      initialEquity: "10000",
      leverage: "3",
      riskPct: "1",
      maxLeverage: "5",
      maxDailyLossPct: "3",
      maxDrawdownPct: "20",
      maxOpenPositions: "3",
      maxTotalExposurePct: "300",
      maxConsecutiveLosses: "4",
      aiFilters: [],
    });
  });

  test("follows whatever defaults the backend reports, with a disabled limit left blank", () => {
    const { defaults } = BACKTEST_OPTIONS;
    const options: BacktestOptions = {
      ...BACKTEST_OPTIONS,
      defaults: {
        ...defaults,
        execution: { ...defaults.execution, timeframe: "1m", entry_order: "market", taker_fee_pct: 0.07 },
        account: { ...defaults.account, sizing: { ...defaults.account.sizing, risk_pct: 0.5 } },
        risk: { ...defaults.risk, max_drawdown_pct: null, max_open_positions: null },
      },
    };

    const values = initialBacktestFormValues(options);

    expect(values).toMatchObject({
      executionTimeframe: "1m",
      entryOrder: "market",
      takerFeePct: "0.07",
      riskPct: "0.5",
      maxDrawdownPct: "",
      maxOpenPositions: "",
    });
  });
});

describe("findSmallestDefinition", () => {
  test("has no answer before a definition is chosen", () => {
    expect(findSmallestDefinition(validValues({ definitions: [] }), BACKTEST_OPTIONS)).toBeNull();
  });

  test("finds the chosen definition on the smallest timeframe", () => {
    const values = validValues({
      definitions: ["order_block_retest_1h", "silver_bullet_5m", "judas_swing_15m"],
    });

    expect(findSmallestDefinition(values, BACKTEST_OPTIONS)).toMatchObject({
      name: "silver_bullet_5m",
      timeframe: "5m",
    });
  });

  test("ignores a name the backend no longer lists", () => {
    const values = validValues({ definitions: ["retired_definition"] });

    expect(findSmallestDefinition(values, BACKTEST_OPTIONS)).toBeNull();
  });
});

describe("validateBacktestForm", () => {
  test("accepts the backend defaults with a name, a definition, a symbol and a range", () => {
    expect(validate()).toEqual({});
  });

  test("points out everything that is missing on an untouched form", () => {
    const errors = validateBacktestForm(
      initialBacktestFormValues(BACKTEST_OPTIONS),
      BACKTEST_OPTIONS,
      MARKET_SYMBOLS,
      MODELS,
    );

    expect(errors).toEqual({
      name: "請輸入回測名稱。",
      definitions: "請至少選擇一份 Setup 定義。",
      symbols: "請至少選擇一個標的。",
      start: "請輸入開始時間。",
      end: "請輸入結束時間。",
    });
  });

  test("refuses a name the backend would reject", () => {
    const message =
      "名稱只能使用英文字母、數字、底線、句點與連字號，以英文字母或數字開頭，最多 64 個字元。";

    expect(validate({ name: "回測一號" })).toEqual({ name: message });
    expect(validate({ name: "-leading-dash" })).toEqual({ name: message });
    expect(validate({ name: "a".repeat(65) })).toEqual({ name: message });
    expect(validate({ name: "  rule_2026.v1-a  " })).toEqual({});
  });

  test("refuses more definitions or symbols than the backend allows", () => {
    const definitions = ["order_block_retest_1h", "ote_entry_1h"];
    const symbolKeys = [BTC_KEY, ETH_KEY];

    expect(validate({ definitions }, withLimits({ max_definitions: 1 }))).toEqual({
      definitions: "一個回測最多 1 份 Setup 定義。",
    });
    expect(validate({ symbolKeys }, withLimits({ max_symbols: 1 }))).toEqual({
      symbols: "一個回測最多 1 個標的。",
    });
  });

  test("refuses symbols from more than one exchange", () => {
    const symbols = [BTC_SYMBOL, OTHER_EXCHANGE_SYMBOL];
    const symbolKeys = [BTC_KEY, "binance:BTC-USDT-SWAP"];

    expect(validate({ symbolKeys }, BACKTEST_OPTIONS, symbols)).toEqual({
      symbols: "一個回測只能包含同一個交易所的標的。",
    });
  });

  test("asks for whichever end of the range is missing", () => {
    expect(validate({ start: "" })).toEqual({ start: "請輸入開始時間。" });
    expect(validate({ end: "" })).toEqual({ end: "請輸入結束時間。" });
  });

  test("refuses a range that does not end after it starts", () => {
    expect(validate({ end: "2026-01-01T00:00" })).toEqual({ end: "結束時間必須晚於開始時間。" });
    expect(validate({ end: "2025-12-31T23:00" })).toEqual({ end: "結束時間必須晚於開始時間。" });
  });

  test("accepts a range of exactly the longest span the backend allows", () => {
    expect(validate({ start: "2010-01-01T00:00", end: "2020-01-09T00:00" })).toEqual({});
  });

  test("refuses a range longer than the backend allows", () => {
    expect(validate({ start: "2010-01-01T00:00", end: "2020-01-09T00:01" })).toEqual({
      end: "時間範圍最長 3660 天。",
    });
  });

  test("refuses a time outside the years the backend supports", () => {
    expect(validate({ start: "1999-12-31T23:59" })).toEqual({
      start: "時間必須介於 2000 年與 2100 年之間。",
    });
    expect(validate({ end: "2100-01-01T00:00" })).toMatchObject({
      end: "時間必須介於 2000 年與 2100 年之間。",
    });
  });

  test("refuses an execution timeframe coarser than the smallest chosen definition, naming both", () => {
    const errors = validate({
      definitions: ["order_block_retest_1h", "silver_bullet_5m"],
      executionTimeframe: "15m",
    });

    expect(errors).toEqual({
      executionTimeframe:
        "撮合時間框架（15m）不可以大於所選 Setup 定義裡最小的時間框架（5m，silver_bullet_5m）：" +
        "撮合用的 K 線不可以比 Setup 所在的時間框架粗。請改用 5m 或更小的時間框架，或取消那份定義。",
    });
  });

  test("accepts an execution timeframe as fine as, or finer than, the smallest chosen definition", () => {
    const definitions = ["order_block_retest_1h", "silver_bullet_5m"];

    expect(validate({ definitions, executionTimeframe: "5m" })).toEqual({});
    expect(validate({ definitions, executionTimeframe: "1m" })).toEqual({});
    expect(validate({ executionTimeframe: "1H" })).toEqual({});
  });

  test("asks for an execution timeframe and an entry order the backend offers", () => {
    expect(validate({ executionTimeframe: "2H", entryOrder: "iceberg" })).toEqual({
      executionTimeframe: "請選擇撮合時間框架。",
      entryOrder: "請選擇進場方式。",
    });
  });

  test("refuses a zero taker fee because a backtest must include fees", () => {
    expect(validate({ takerFeePct: "0" })).toEqual({
      takerFeePct: "請輸入大於 0、不超過 5 的數值：回測必須包含手續費。",
    });
  });

  test("accepts a zero maker fee", () => {
    expect(validate({ makerFeePct: "0" })).toEqual({});
  });

  test("refuses costs above the backend's ceiling", () => {
    expect(validate({ makerFeePct: "5.1", slippagePct: "6", spreadPct: "-1" })).toEqual({
      makerFeePct: "請輸入介於 0 到 5 之間的數值。",
      slippagePct: "請輸入介於 0 到 5 之間的數值。",
      spreadPct: "請輸入介於 0 到 5 之間的數值。",
    });
  });

  test("refuses slippage and spread that are both zero because a backtest must include slippage", () => {
    expect(validate({ slippagePct: "0", spreadPct: "0" })).toEqual({
      slippagePct: "滑價與點差不可以都是 0：回測必須包含滑價。",
    });
  });

  test("accepts zero slippage when there is a spread, and zero spread when there is slippage", () => {
    expect(validate({ slippagePct: "0", spreadPct: "0.01" })).toEqual({});
    expect(validate({ slippagePct: "0.02", spreadPct: "0" })).toEqual({});
  });

  test("checks the account settings against the backend's ranges", () => {
    expect(validate({ initialEquity: "0", leverage: "126", riskPct: "101" })).toEqual({
      initialEquity: "請輸入大於 0、不超過 1,000,000,000,000 的數值。",
      leverage: "請輸入大於 0、不超過 125 的數值。",
      riskPct: "請輸入大於 0、不超過 100 的數值。",
    });
  });

  test("refuses a leverage above the maximum leverage", () => {
    expect(validate({ leverage: "10", maxLeverage: "5" })).toEqual({
      leverage: "槓桿（10）超過最大槓桿（5）：請調低槓桿，或在進階設定調高最大槓桿。",
    });
    expect(validate({ leverage: "5", maxLeverage: "5" })).toEqual({});
  });

  test("checks the risk limits and lets all but the maximum leverage be blank", () => {
    const blank = {
      maxDailyLossPct: "",
      maxDrawdownPct: "",
      maxOpenPositions: "",
      maxTotalExposurePct: "",
      maxConsecutiveLosses: "",
    };

    expect(validate(blank)).toEqual({});
    expect(
      validate({
        maxLeverage: "",
        maxDailyLossPct: "0",
        maxDrawdownPct: "101",
        maxOpenPositions: "1.5",
        maxTotalExposurePct: "100001",
        maxConsecutiveLosses: "0",
      }),
    ).toEqual({
      maxLeverage: "請輸入大於 0 的數值。",
      maxDailyLossPct: "請輸入大於 0、不超過 100 的數值，或留白表示不限制。",
      maxDrawdownPct: "請輸入大於 0、不超過 100 的數值，或留白表示不限制。",
      maxOpenPositions: "請輸入介於 1 到 10,000 之間的整數，或留白表示不限制。",
      maxTotalExposurePct: "請輸入大於 0、不超過 100,000 的數值，或留白表示不限制。",
      maxConsecutiveLosses: "請輸入介於 1 到 10,000 之間的整數，或留白表示不限制。",
    });
  });

  test("checks every AI filter row against the limit of its kind of model", () => {
    const errors = validate({
      aiFilters: [
        { key: "1", modelId: CLASSIFICATION_MODEL_ID, threshold: "1.5" },
        { key: "2", modelId: REGRESSION_MODEL_ID, threshold: "1.5" },
        { key: "3", modelId: REGRESSION_MODEL_ID, threshold: "" },
      ],
    });

    expect(errors).toEqual({
      "aiFilter.1.threshold":
        "分類模型的門檻是校準後的停利機率下限，請輸入 0 到 1 之間的數值。",
      "aiFilter.3.model": "這個模型已經在另一列選過了：同一個模型只能用一次。",
      "aiFilter.3.threshold": "請輸入門檻。",
    });
  });

  test("refuses more AI filters than the backend allows", () => {
    const aiFilters = [
      { key: "1", modelId: CLASSIFICATION_MODEL_ID, threshold: "0.6" },
      { key: "2", modelId: REGRESSION_MODEL_ID, threshold: "0.2" },
    ];

    expect(validate({ aiFilters }, withLimits({ max_ai_filters: 1 }))).toEqual({
      aiFilters: "AI 過濾最多 1 個。",
    });
  });
});

describe("buildBacktestRequest", () => {
  test("sends numbers as numbers and leaves out the AI filters when there are none", () => {
    const request = buildBacktestRequest(validValues(), BACKTEST_OPTIONS, MARKET_SYMBOLS);

    expect(request).toEqual({
      name: "rule-2026",
      spec: {
        exchange: "okx",
        symbols: ["BTC-USDT-SWAP"],
        start: "2026-01-01T00:00:00Z",
        end: "2026-06-01T00:00:00Z",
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
    expect("ai_filters" in request.spec).toBe(false);
  });

  test("lists symbols and definitions in the backend's order, whatever order they were ticked in", () => {
    const values = validValues({
      symbolKeys: [ETH_KEY, BTC_KEY],
      definitions: ["sweep_mss_fvg_15m", "breaker_retest_1h"],
    });

    const { spec } = buildBacktestRequest(values, BACKTEST_OPTIONS, MARKET_SYMBOLS);

    expect(spec.symbols).toEqual([BTC_SYMBOL.symbol, UNSYNCED_SYMBOL.symbol]);
    expect(spec.definitions).toEqual(["breaker_retest_1h", "sweep_mss_fvg_15m"]);
  });

  test("sends null for every risk limit left blank and whole numbers for the counts", () => {
    const values = validValues({
      maxDailyLossPct: "",
      maxDrawdownPct: " ",
      maxOpenPositions: "7",
      maxTotalExposurePct: "",
      maxConsecutiveLosses: "",
    });

    const { risk } = buildBacktestRequest(values, BACKTEST_OPTIONS, MARKET_SYMBOLS).spec;

    expect(risk).toEqual({
      max_leverage: 5,
      max_daily_loss_pct: null,
      max_drawdown_pct: null,
      max_open_positions: 7,
      max_total_exposure_pct: null,
      max_consecutive_losses: null,
    });
    expect(Number.isInteger(risk.max_open_positions)).toBe(true);
  });

  test("sends each AI filter with its model and a numeric threshold", () => {
    const values = validValues({
      aiFilters: [
        { key: "1", modelId: CLASSIFICATION_MODEL_ID, threshold: "0.55" },
        { key: "4", modelId: REGRESSION_MODEL_ID, threshold: "-0.25" },
      ],
    });

    const { spec } = buildBacktestRequest(values, BACKTEST_OPTIONS, MARKET_SYMBOLS);

    expect(spec.ai_filters).toEqual([
      { model_id: CLASSIFICATION_MODEL_ID, threshold: 0.55 },
      { model_id: REGRESSION_MODEL_ID, threshold: -0.25 },
    ]);
  });

  test("trims the name and names the exchange of the chosen symbols", () => {
    const symbols = [OTHER_EXCHANGE_SYMBOL];
    const values = validValues({ name: "  rule-2026  ", symbolKeys: ["binance:BTC-USDT-SWAP"] });

    const request = buildBacktestRequest(values, BACKTEST_OPTIONS, symbols);

    expect(request.name).toBe("rule-2026");
    expect(request.spec.exchange).toBe("binance");
  });

  test("has no exchange to name when none of the chosen symbols is listed any more", () => {
    const { spec } = buildBacktestRequest(validValues(), BACKTEST_OPTIONS, []);

    expect(spec.exchange).toBeUndefined();
    expect(spec.symbols).toEqual([]);
  });

  test("refuses to build a request without a complete range", () => {
    const build = (patch: Partial<BacktestFormValues>) => () =>
      buildBacktestRequest(validValues(patch), BACKTEST_OPTIONS, MARKET_SYMBOLS);

    expect(build({ start: "" })).toThrow("沒有完整的時間範圍，無法建立回測請求。");
    expect(build({ end: "not-a-date" })).toThrow("沒有完整的時間範圍，無法建立回測請求。");
  });

  test("refuses to build a request from a number that did not pass the checks", () => {
    const build = (patch: Partial<BacktestFormValues>) => () =>
      buildBacktestRequest(validValues(patch), BACKTEST_OPTIONS, MARKET_SYMBOLS);

    expect(build({ takerFeePct: "0" })).toThrow(
      "吃單手續費 % taker_fee_pct沒有通過檢查，無法建立回測請求。",
    );
    expect(build({ maxLeverage: "" })).toThrow(
      "最大槓桿 max_leverage沒有通過檢查，無法建立回測請求。",
    );
    expect(build({ maxOpenPositions: "2.5" })).toThrow(
      "最多同時持有部位數 max_open_positions沒有通過檢查，無法建立回測請求。",
    );
  });

  test("refuses to build a request from an AI filter without a model or a usable threshold", () => {
    const build = (modelId: string, threshold: string) => () =>
      buildBacktestRequest(
        validValues({ aiFilters: [{ key: "1", modelId, threshold }] }),
        BACKTEST_OPTIONS,
        MARKET_SYMBOLS,
      );

    expect(build("", "0.5")).toThrow("AI 過濾沒有通過檢查，無法建立回測請求。");
    expect(build(CLASSIFICATION_MODEL_ID, "")).toThrow("AI 過濾沒有通過檢查，無法建立回測請求。");
    expect(build(CLASSIFICATION_MODEL_ID, "1000")).toThrow(
      "AI 過濾沒有通過檢查，無法建立回測請求。",
    );
  });
});
