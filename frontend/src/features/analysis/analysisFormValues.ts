import { compactErrors, parseUtcInput, type FieldErrors } from "@/lib/formInput";
import { symbolKey } from "@/lib/marketSymbols";
import type { AnalysisRequest } from "@/types/analysis";
import { TIMEFRAMES, type MarketSymbol, type Timeframe } from "@/types/market";

/** 表單目前的內容。 */
export interface AnalysisFormValues {
  /** 選取的標的（`symbolKey`）；一次只分析一個標的。 */
  symbolKey: string | null;
  timeframes: readonly Timeframe[];
  /** `<input type="datetime-local">` 的值，一律視為 UTC。留白表示不限制。 */
  start: string;
  end: string;
  /** 進階設定：JSON 物件的文字，只列出想改的參數。留白表示全部使用預設值。 */
  config: string;
}

export type AnalysisFormField = "symbol" | "timeframes" | "start" | "end" | "config";

export type AnalysisFormErrors = FieldErrors<AnalysisFormField>;

/** 標的與時間框架由使用者自己選，不預先勾選；範圍與進階設定預設留白。 */
export const INITIAL_ANALYSIS_FORM_VALUES: AnalysisFormValues = {
  symbolKey: null,
  timeframes: [],
  start: "",
  end: "",
  config: "",
};

/** 進階設定的文字解析之後的結果。 */
export type ConfigInput =
  | { kind: "empty" }
  | { kind: "valid"; config: Record<string, unknown> }
  | { kind: "invalid"; message: string };

const CONFIG_NOT_AN_OBJECT =
  '進階設定必須是 JSON 物件，例如 { "swing": { "external_left": 8 } }。';

function isJsonObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * 解析進階設定。後端只接受物件（每個 key 是一組規則的參數）；
 * 參數名稱與範圍由後端檢查，這裡只確認它是合法的 JSON 物件，避免送出一定會被拒絕的內容。
 */
export function parseConfigInput(text: string): ConfigInput {
  if (text.trim() === "") {
    return { kind: "empty" };
  }
  try {
    const parsed: unknown = JSON.parse(text);
    return isJsonObject(parsed)
      ? { kind: "valid", config: parsed }
      : { kind: "invalid", message: CONFIG_NOT_AN_OBJECT };
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    return { kind: "invalid", message: `進階設定不是合法的 JSON（${reason}）。` };
  }
}

function findSymbol(
  values: AnalysisFormValues,
  symbols: readonly MarketSymbol[],
): MarketSymbol | undefined {
  return symbols.find((symbol) => symbolKey(symbol) === values.symbolKey);
}

/** 起訖時間都是選填；填了就必須是合法的時間，兩個都填時結束要晚於開始。 */
function validateRange(values: AnalysisFormValues): AnalysisFormErrors {
  const start = values.start === "" ? undefined : parseUtcInput(values.start);
  const end = values.end === "" ? undefined : parseUtcInput(values.end);
  if (start === null || end === null) {
    return compactErrors<AnalysisFormField>({
      start: start === null ? "開始時間的格式不正確。" : undefined,
      end: end === null ? "結束時間的格式不正確。" : undefined,
    });
  }
  if (start === undefined || end === undefined) {
    return {};
  }
  return Date.parse(end) > Date.parse(start) ? {} : { end: "結束時間必須晚於開始時間。" };
}

/** 送出之前的檢查，規則與後端的請求格式一致，讓使用者不必等後端回 422 才知道哪裡漏填。 */
export function validateAnalysisForm(
  values: AnalysisFormValues,
  symbols: readonly MarketSymbol[],
): AnalysisFormErrors {
  const config = parseConfigInput(values.config);

  return compactErrors<AnalysisFormField>({
    symbol: findSymbol(values, symbols) === undefined ? "請選擇一個標的。" : undefined,
    timeframes: values.timeframes.length === 0 ? "請至少選擇一個時間框架。" : undefined,
    ...validateRange(values),
    config: config.kind === "invalid" ? config.message : undefined,
  });
}

/**
 * 把表單內容轉成 `POST /api/v1/analysis/run` 的 body。
 * 時間框架依固定的順序排列，與勾選的先後無關；沒有填的範圍與進階設定不會出現在請求裡。
 *
 * @throws 沒有選擇清單裡的標的時（送出之前應該先通過 `validateAnalysisForm`）
 */
export function buildAnalysisRequest(
  values: AnalysisFormValues,
  symbols: readonly MarketSymbol[],
): AnalysisRequest {
  const symbol = findSymbol(values, symbols);
  if (symbol === undefined) {
    throw new Error("沒有選擇標的，無法建立分析請求。");
  }
  const config = parseConfigInput(values.config);

  return {
    exchange: symbol.exchange,
    symbol: symbol.symbol,
    timeframes: TIMEFRAMES.filter((timeframe) => values.timeframes.includes(timeframe)),
    ...(values.start === "" ? {} : { start: parseUtcInput(values.start) ?? undefined }),
    ...(values.end === "" ? {} : { end: parseUtcInput(values.end) ?? undefined }),
    ...(config.kind === "valid" ? { config: config.config } : {}),
  };
}
