import { compactErrors, parseUtcInput, type FieldErrors } from "@/lib/formInput";
import { listExchanges, symbolKey } from "@/lib/marketSymbols";
import { timeframeRank } from "@/lib/timeframes";
import type {
  AiFilterRequest,
  BacktestDefinitionOption,
  BacktestOptions,
  BacktestRequest,
  StrategySpecRequest,
} from "@/types/backtest";
import type { MarketSymbol } from "@/types/market";
import type { Model } from "@/types/training";

import {
  parseThreshold,
  validateAiFilters,
  type AiFilterField,
  type AiFilterValues,
} from "./aiFilterValues";
import {
  NUMBER_FIELD_SPECS,
  NUMBER_FIELDS,
  parseNumberField,
  validateNumberField,
  type NumberField,
} from "./backtestFormFields";

const MAX_NAME_LENGTH = 64;

/** 與後端的 `BACKTEST_NAME_PATTERN` 相同。 */
const BACKTEST_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/**
 * 與後端相同的時間範圍限制（`core/timeframes.py` 的 `MIN_YEAR`／`MAX_YEAR`、
 * `modules/datasets/recipe.py` 的 `MAX_RANGE_DAYS`）。這裡只是讓使用者在送出前就看到問題；
 * 真正的判斷仍然由後端做。
 */
const MIN_YEAR = 2000;
const MAX_YEAR = 2100;
const MAX_RANGE_DAYS = 3660;
const MS_PER_DAY = 86_400_000;
const UNSUPPORTED_YEAR_MESSAGE = `時間必須介於 ${MIN_YEAR} 年與 ${MAX_YEAR} 年之間。`;

/** 表單上的「每筆風險 %」對應的部位大小算法（backend 的 SizingMethod）。 */
const FIXED_FRACTIONAL = "fixed_fractional";

/** 吃單成交多付半個點差（backend 的 `ExecutionConfig.taker_slip`）。 */
const SPREAD_SHARE = 2;

/**
 * 策略設定的表單內容：回測與模擬交易共用的部分（沒有時間範圍）。
 * 數值欄位保留使用者輸入的文字。
 */
export interface StrategyFormValues extends Record<NumberField, string> {
  name: string;
  /** 勾選的 Setup 定義（名稱）。 */
  definitions: readonly string[];
  /** 勾選的標的（`symbolKey`）。 */
  symbolKeys: readonly string[];
  /** 用哪個時間框架的 K 線撮合。 */
  executionTimeframe: string;
  entryOrder: string;
  aiFilters: readonly AiFilterValues[];
}

/** 回測表單目前的內容：策略設定加上時間範圍。 */
export interface BacktestFormValues extends StrategyFormValues {
  /** `<input type="datetime-local">` 的值，一律視為 UTC。 */
  start: string;
  end: string;
}

export type StrategyFormField =
  | "name"
  | "definitions"
  | "symbols"
  | "executionTimeframe"
  | "entryOrder"
  | NumberField
  | "aiFilters"
  | AiFilterField;

export type BacktestFormField = StrategyFormField | "start" | "end";

export type StrategyFormErrors = FieldErrors<StrategyFormField>;

export type BacktestFormErrors = FieldErrors<BacktestFormField>;

/** 預設值在表單裡的樣子：數字轉成文字，null（不限制）是留白。 */
function toText(value: number | null): string {
  return value === null ? "" : String(value);
}

/**
 * 策略設定一開始的內容。名稱、定義與標的由使用者自己決定；
 * 撮合、成本、帳戶與風險限制的每一個值都來自後端選項的 `defaults`。
 */
export function initialStrategyFormValues(options: BacktestOptions): StrategyFormValues {
  const { execution, account, risk } = options.defaults;

  return {
    name: "",
    definitions: [],
    symbolKeys: [],
    executionTimeframe: execution.timeframe,
    entryOrder: execution.entry_order,
    makerFeePct: toText(execution.maker_fee_pct),
    takerFeePct: toText(execution.taker_fee_pct),
    slippagePct: toText(execution.slippage_pct),
    spreadPct: toText(execution.spread_pct),
    initialEquity: toText(account.initial_equity),
    leverage: toText(account.leverage),
    riskPct: toText(account.sizing.risk_pct),
    maxLeverage: toText(risk.max_leverage),
    maxDailyLossPct: toText(risk.max_daily_loss_pct),
    maxDrawdownPct: toText(risk.max_drawdown_pct),
    maxOpenPositions: toText(risk.max_open_positions),
    maxTotalExposurePct: toText(risk.max_total_exposure_pct),
    maxConsecutiveLosses: toText(risk.max_consecutive_losses),
    aiFilters: [],
  };
}

/**
 * 回測表單一開始的內容：策略設定的預設值（`GET /backtests/options` 的 `defaults`），
 * 範圍由使用者自己決定。
 */
export function initialBacktestFormValues(options: BacktestOptions): BacktestFormValues {
  return { ...initialStrategyFormValues(options), start: "", end: "" };
}

function selectSymbols(
  values: StrategyFormValues,
  symbols: readonly MarketSymbol[],
): MarketSymbol[] {
  return symbols.filter((symbol) => values.symbolKeys.includes(symbolKey(symbol)));
}

/** 勾選的定義，依後端清單的順序；已經不在清單裡的名稱不算。 */
function selectDefinitions(
  values: StrategyFormValues,
  options: BacktestOptions,
): BacktestDefinitionOption[] {
  return options.definitions.filter((definition) => values.definitions.includes(definition.name));
}

/** 勾選的定義裡，Setup 所在的時間框架最小的那一份；還沒有勾選時是 null。 */
export function findSmallestDefinition(
  values: StrategyFormValues,
  options: BacktestOptions,
): BacktestDefinitionOption | null {
  const selected = selectDefinitions(values, options);
  if (selected.length === 0) {
    return null;
  }
  return selected.reduce((smallest, definition) =>
    timeframeRank(definition.timeframe) < timeframeRank(smallest.timeframe) ? definition : smallest,
  );
}

function validateName(name: string): string | undefined {
  const trimmed = name.trim();
  if (trimmed === "") {
    return "請輸入回測名稱。";
  }
  return BACKTEST_NAME_PATTERN.test(trimmed)
    ? undefined
    : `名稱只能使用英文字母、數字、底線、句點與連字號，以英文字母或數字開頭，最多 ${MAX_NAME_LENGTH} 個字元。`;
}

function validateDefinitions(
  selected: readonly BacktestDefinitionOption[],
  options: BacktestOptions,
): string | undefined {
  if (selected.length === 0) {
    return "請至少選擇一份 Setup 定義。";
  }
  const limit = options.limits.max_definitions;
  return selected.length > limit ? `一個回測最多 ${limit} 份 Setup 定義。` : undefined;
}

function validateSymbols(
  selected: readonly MarketSymbol[],
  options: BacktestOptions,
): string | undefined {
  if (selected.length === 0) {
    return "請至少選擇一個標的。";
  }
  const limit = options.limits.max_symbols;
  if (selected.length > limit) {
    return `一個回測最多 ${limit} 個標的。`;
  }
  return listExchanges(selected).length > 1 ? "一個回測只能包含同一個交易所的標的。" : undefined;
}

/** 後端只接受 [MIN_YEAR, MAX_YEAR) 之間的時間。 */
function isSupportedYear(iso: string): boolean {
  const year = new Date(iso).getUTCFullYear();
  return year >= MIN_YEAR && year < MAX_YEAR;
}

function describeMoment(iso: string | null, missingMessage: string): string | undefined {
  if (iso === null) {
    return missingMessage;
  }
  return isSupportedYear(iso) ? undefined : UNSUPPORTED_YEAR_MESSAGE;
}

/**
 * 起訖時間都必填、落在後端支援的年份、結束晚於開始，而且不超過後端允許的最長範圍。
 * 兩個都有問題時一次指出來。
 */
function validateRange(values: BacktestFormValues): BacktestFormErrors {
  const start = parseUtcInput(values.start);
  const end = parseUtcInput(values.end);
  const errors = compactErrors<BacktestFormField>({
    start: describeMoment(start, "請輸入開始時間。"),
    end: describeMoment(end, "請輸入結束時間。"),
  });
  if (start === null || end === null || Object.keys(errors).length > 0) {
    return errors;
  }
  const spanMs = Date.parse(end) - Date.parse(start);
  if (spanMs <= 0) {
    return { end: "結束時間必須晚於開始時間。" };
  }
  return spanMs > MAX_RANGE_DAYS * MS_PER_DAY ? { end: `時間範圍最長 ${MAX_RANGE_DAYS} 天。` } : {};
}

/**
 * 撮合用的時間框架不可以比 Setup 所在的時間框架粗（後端建立回測時也會檢查）。
 * 還沒有勾選定義時只檢查有沒有選。
 */
function validateExecutionTimeframe(
  values: StrategyFormValues,
  options: BacktestOptions,
): string | undefined {
  const timeframe = values.executionTimeframe;
  if (!options.execution_timeframes.includes(timeframe)) {
    return "請選擇撮合時間框架。";
  }
  const smallest = findSmallestDefinition(values, options);
  if (smallest === null || timeframeRank(timeframe) <= timeframeRank(smallest.timeframe)) {
    return undefined;
  }
  return (
    `撮合時間框架（${timeframe}）不可以大於所選 Setup 定義裡最小的時間框架` +
    `（${smallest.timeframe}，${smallest.name}）：撮合用的 K 線不可以比 Setup 所在的時間框架粗。` +
    `請改用 ${smallest.timeframe} 或更小的時間框架，或取消那份定義。`
  );
}

function validateNumbers(values: StrategyFormValues): StrategyFormErrors {
  const entries = NUMBER_FIELDS.map((spec) => [
    spec.field,
    validateNumberField(values[spec.field], spec),
  ]);
  return compactErrors<StrategyFormField>(Object.fromEntries(entries));
}

/** 欄位的數值；留白或不合規則時是 null。 */
function readNumber(values: StrategyFormValues, field: NumberField): number | null {
  return parseNumberField(values[field], NUMBER_FIELD_SPECS[field]) ?? null;
}

/**
 * 跨欄位的規則（各欄位本身都合規時才檢查）：
 * 滑價加上半個點差必須大於 0（回測必須包含滑價），帳戶的槓桿不可以超過最大槓桿。
 */
function validateCombinations(values: StrategyFormValues): StrategyFormErrors {
  const slippage = readNumber(values, "slippagePct");
  const spread = readNumber(values, "spreadPct");
  const leverage = readNumber(values, "leverage");
  const maxLeverage = readNumber(values, "maxLeverage");
  const hasNoSlippage =
    slippage !== null && spread !== null && slippage + spread / SPREAD_SHARE <= 0;
  const isOverLeveraged = leverage !== null && maxLeverage !== null && leverage > maxLeverage;

  return compactErrors<StrategyFormField>({
    slippagePct: hasNoSlippage ? "滑價與點差不可以都是 0：回測必須包含滑價。" : undefined,
    leverage: isOverLeveraged
      ? `槓桿（${leverage}）超過最大槓桿（${maxLeverage}）：請調低槓桿，或在進階設定調高最大槓桿。`
      : undefined,
  });
}

/**
 * 策略設定送出之前的檢查（時間範圍以外的每一項），規則與後端一致，
 * 讓使用者不必等後端回 422 才知道哪裡填錯。
 *
 * @param models AI 過濾可以選的模型；清單還沒有取得時傳空陣列
 */
export function validateStrategyForm(
  values: StrategyFormValues,
  options: BacktestOptions,
  symbols: readonly MarketSymbol[],
  models: readonly Model[],
): StrategyFormErrors {
  return compactErrors<StrategyFormField>({
    name: validateName(values.name),
    definitions: validateDefinitions(selectDefinitions(values, options), options),
    symbols: validateSymbols(selectSymbols(values, symbols), options),
    executionTimeframe: validateExecutionTimeframe(values, options),
    entryOrder: options.entry_orders.includes(values.entryOrder) ? undefined : "請選擇進場方式。",
    ...validateNumbers(values),
    ...validateCombinations(values),
    ...validateAiFilters(values.aiFilters, models, options.limits.max_ai_filters),
  });
}

/**
 * 回測表單送出之前的檢查：策略設定加上時間範圍。
 *
 * @param models AI 過濾可以選的模型；清單還沒有取得時傳空陣列
 */
export function validateBacktestForm(
  values: BacktestFormValues,
  options: BacktestOptions,
  symbols: readonly MarketSymbol[],
  models: readonly Model[],
): BacktestFormErrors {
  return {
    ...validateStrategyForm(values, options, symbols, models),
    ...validateRange(values),
  };
}

function invalidField(label: string): Error {
  return new Error(`${label}沒有通過檢查，無法建立回測請求。`);
}

/** 可以留白的欄位：留白是 null（不限制）。 */
function readLimit(values: StrategyFormValues, field: NumberField): number | null {
  const spec = NUMBER_FIELD_SPECS[field];
  const value = parseNumberField(values[field], spec);
  if (value === undefined) {
    throw invalidField(spec.label);
  }
  return value;
}

/** 一定要有值的欄位。 */
function requireNumber(values: StrategyFormValues, field: NumberField): number {
  const value = readNumber(values, field);
  if (value === null) {
    throw invalidField(NUMBER_FIELD_SPECS[field].label);
  }
  return value;
}

function buildAiFilters(filters: readonly AiFilterValues[]): AiFilterRequest[] {
  return filters.map((filter) => {
    // 各模型自己的範圍由 `validateBacktestForm` 檢查；這裡只確認它是後端收得下的數值。
    const threshold = parseThreshold(filter.threshold, null);
    if (filter.modelId === "" || threshold === undefined) {
      throw invalidField("AI 過濾");
    }
    return { model_id: filter.modelId, threshold };
  });
}

/**
 * 把策略設定轉成後端的策略規格（沒有時間範圍）。
 * 標的與定義依後端清單的順序排列，與勾選的先後無關；數值一律是數字（後端以嚴格模式解析），
 * 留白的風險限制送出 null（不限制）；沒有 AI 過濾時不送 `ai_filters`。
 *
 * @throws 內容沒有通過 `validateStrategyForm` 時（送出之前應該先檢查）
 */
export function buildStrategySpec(
  values: StrategyFormValues,
  options: BacktestOptions,
  symbols: readonly MarketSymbol[],
): StrategySpecRequest {
  const selected = selectSymbols(values, symbols);
  const aiFilters = buildAiFilters(values.aiFilters);

  return {
    exchange: selected[0]?.exchange,
    symbols: selected.map((symbol) => symbol.symbol),
    definitions: selectDefinitions(values, options).map((definition) => definition.name),
    execution: {
      timeframe: values.executionTimeframe,
      entry_order: values.entryOrder,
      maker_fee_pct: requireNumber(values, "makerFeePct"),
      taker_fee_pct: requireNumber(values, "takerFeePct"),
      slippage_pct: requireNumber(values, "slippagePct"),
      spread_pct: requireNumber(values, "spreadPct"),
    },
    account: {
      initial_equity: requireNumber(values, "initialEquity"),
      leverage: requireNumber(values, "leverage"),
      sizing: { method: FIXED_FRACTIONAL, risk_pct: requireNumber(values, "riskPct") },
    },
    risk: {
      max_leverage: requireNumber(values, "maxLeverage"),
      max_daily_loss_pct: readLimit(values, "maxDailyLossPct"),
      max_drawdown_pct: readLimit(values, "maxDrawdownPct"),
      max_open_positions: readLimit(values, "maxOpenPositions"),
      max_total_exposure_pct: readLimit(values, "maxTotalExposurePct"),
      max_consecutive_losses: readLimit(values, "maxConsecutiveLosses"),
    },
    ...(aiFilters.length === 0 ? {} : { ai_filters: aiFilters }),
  };
}

/**
 * 把表單內容轉成 `POST /api/v1/backtests` 的 body：策略規格加上時間範圍。
 *
 * @throws 內容沒有通過 `validateBacktestForm` 時（送出之前應該先檢查）
 */
export function buildBacktestRequest(
  values: BacktestFormValues,
  options: BacktestOptions,
  symbols: readonly MarketSymbol[],
): BacktestRequest {
  const start = parseUtcInput(values.start);
  const end = parseUtcInput(values.end);
  if (start === null || end === null) {
    throw new Error("沒有完整的時間範圍，無法建立回測請求。");
  }
  return {
    name: values.name.trim(),
    spec: { ...buildStrategySpec(values, options, symbols), start, end },
  };
}
