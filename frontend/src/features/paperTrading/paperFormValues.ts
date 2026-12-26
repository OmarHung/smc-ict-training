import {
  buildStrategySpec,
  initialStrategyFormValues,
  validateStrategyForm,
  type StrategyFormField,
  type StrategyFormValues,
} from "@/features/backtesting/backtestFormValues";
import { parseDecimalInput, type FieldErrors } from "@/lib/formInput";
import type { BacktestOptions } from "@/types/backtest";
import type { MarketSymbol } from "@/types/market";
import type { PaperOptions, PaperStartRequest } from "@/types/paperTrading";
import type { Model } from "@/types/training";

import { rewordErrors } from "./paperWording";

const MIN_DAYS = 1;

/** 開始模擬交易的表單內容：策略設定（與回測相同，沒有時間範圍）加上最多進行幾天。 */
export interface PaperFormValues extends StrategyFormValues {
  /** 最多進行幾天；留白表示使用後端的預設值。保留使用者輸入的文字。 */
  maxDays: string;
}

export type PaperFormField = StrategyFormField | "maxDays";

export type PaperFormErrors = FieldErrors<PaperFormField>;

/**
 * 策略設定可以選的內容與上限。模擬交易一次最多使用的模型數量（`limits.max_ai_filters`）
 * 比回測少，以模擬交易自己的上限為準。
 */
export function toStrategyOptions(options: PaperOptions): BacktestOptions {
  return {
    ...options.strategy,
    limits: { ...options.strategy.limits, max_ai_filters: options.limits.max_ai_filters },
  };
}

/** 表單一開始的內容：策略設定與天數的每一個預設值都來自 `GET /paper-trading/options`。 */
export function initialPaperFormValues(options: PaperOptions): PaperFormValues {
  return {
    ...initialStrategyFormValues(options.strategy),
    maxDays: String(options.limits.default_session_days),
  };
}

/**
 * 「最多幾天」的數值：留白是 null（使用後端的預設值）；不是 1 到上限之間的整數時是 undefined。
 */
export function parseMaxDays(text: string, options: PaperOptions): number | null | undefined {
  if (text.trim() === "") {
    return null;
  }
  const days = parseDecimalInput(text);
  const isAccepted =
    days !== null &&
    Number.isInteger(days) &&
    days >= MIN_DAYS &&
    days <= options.limits.max_session_days;
  return isAccepted ? days : undefined;
}

function validateMaxDays(text: string, options: PaperOptions): string | undefined {
  return parseMaxDays(text, options) === undefined
    ? `請輸入 ${MIN_DAYS} 到 ${options.limits.max_session_days} 之間的整數，或留白使用預設值。`
    : undefined;
}

/**
 * 送出之前的檢查，規則與後端一致，讓使用者不必等後端回 422 才知道哪裡填錯。
 * 策略設定沿用回測表單的檢查（訊息換成模擬交易的用語）。
 *
 * @param models 可以選的模型；清單還沒有取得時傳空陣列
 */
export function validatePaperForm(
  values: PaperFormValues,
  options: PaperOptions,
  symbols: readonly MarketSymbol[],
  models: readonly Model[],
): PaperFormErrors {
  const maxDays = validateMaxDays(values.maxDays, options);
  return {
    ...rewordErrors(validateStrategyForm(values, toStrategyOptions(options), symbols, models)),
    ...(maxDays === undefined ? {} : { maxDays }),
  };
}

/**
 * 把表單內容轉成 `POST /api/v1/paper-trading/start` 的 body。
 * 策略設定不含時間範圍（開始時間由後端在啟動當下決定）；天數留白時不送 `max_days`。
 *
 * @throws 內容沒有通過 `validatePaperForm` 時（送出之前應該先檢查）
 */
export function buildPaperStartRequest(
  values: PaperFormValues,
  options: PaperOptions,
  symbols: readonly MarketSymbol[],
): PaperStartRequest {
  const maxDays = parseMaxDays(values.maxDays, options);
  if (maxDays === undefined) {
    throw new Error("最多幾天沒有通過檢查，無法建立模擬交易請求。");
  }
  return {
    name: values.name.trim(),
    spec: buildStrategySpec(values, toStrategyOptions(options), symbols),
    ...(maxDays === null ? {} : { max_days: maxDays }),
  };
}
