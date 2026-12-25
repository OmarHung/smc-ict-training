import { listExchanges, symbolKey } from "@/lib/marketSymbols";
import {
  SYNC_DATA_TYPES,
  TIMEFRAMES,
  type MarketSymbol,
  type RequestableSyncMode,
  type SyncDataType,
  type SyncRequest,
  type Timeframe,
} from "@/types/market";

/** 後端一次請求接受的標的數量上限（backend/app/schemas/market.py 的 MAX_SYMBOLS_PER_REQUEST）。 */
export const MAX_SYMBOLS_PER_REQUEST = 20;

/** 表單目前的內容。 */
export interface SyncFormValues {
  /** 勾選的標的（`symbolKey`）。 */
  symbolKeys: readonly string[];
  dataTypes: readonly SyncDataType[];
  timeframes: readonly Timeframe[];
  mode: RequestableSyncMode;
  /** `<input type="datetime-local">` 的值，一律視為 UTC。只有回補會用到。 */
  start: string;
  end: string;
}

export type SyncFormField = "symbols" | "dataTypes" | "timeframes" | "start" | "end";

/** 每個欄位的錯誤訊息；沒有錯誤的欄位不會出現。 */
export type SyncFormErrors = Partial<Record<SyncFormField, string>>;

/** 預設同步 K 線、使用增量模式；標的與時間框架由使用者自己選，不預先勾選。 */
export const INITIAL_SYNC_FORM_VALUES: SyncFormValues = {
  symbolKeys: [],
  dataTypes: ["candles"],
  timeframes: [],
  mode: "incremental",
  start: "",
  end: "",
};

/** `datetime-local` 的格式：`YYYY-MM-DDTHH:mm`，有些瀏覽器會帶秒數。 */
const LOCAL_DATETIME_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/;
const LOCAL_DATETIME_WITHOUT_SECONDS_LENGTH = 16;

/** 勾選或取消一個項目；回傳新的陣列，不改動原本的。 */
export function toggleItem<Item>(items: readonly Item[], item: Item): Item[] {
  return items.includes(item) ? items.filter((existing) => existing !== item) : [...items, item];
}

/**
 * 把 `datetime-local` 的值當成 UTC，轉成後端要求的帶時區 ISO 8601 時間。
 * 空白或格式不對時回傳 null。
 */
export function parseUtcInput(value: string): string | null {
  if (!LOCAL_DATETIME_PATTERN.test(value)) {
    return null;
  }
  const withSeconds = value.length === LOCAL_DATETIME_WITHOUT_SECONDS_LENGTH ? `${value}:00` : value;
  const iso = `${withSeconds}Z`;
  return Number.isNaN(Date.parse(iso)) ? null : iso;
}

/** 只有 K 線需要時間框架。 */
export function needsTimeframes(values: SyncFormValues): boolean {
  return values.dataTypes.includes("candles");
}

function selectSymbols(values: SyncFormValues, symbols: readonly MarketSymbol[]): MarketSymbol[] {
  return symbols.filter((symbol) => values.symbolKeys.includes(symbolKey(symbol)));
}

function validateSymbols(selected: readonly MarketSymbol[]): string | undefined {
  if (selected.length === 0) {
    return "請至少選擇一個標的。";
  }
  if (selected.length > MAX_SYMBOLS_PER_REQUEST) {
    return `一次最多同步 ${MAX_SYMBOLS_PER_REQUEST} 個標的。`;
  }
  if (listExchanges(selected).length > 1) {
    return "一次只能同步同一個交易所的標的。";
  }
  return undefined;
}

/** 去掉沒有錯誤的欄位，方便用「是不是空物件」判斷表單能不能送出。 */
function compactErrors(errors: Record<string, string | undefined>): SyncFormErrors {
  return Object.fromEntries(Object.entries(errors).filter(([, message]) => message !== undefined));
}

/** 回補必須有起訖時間，而且結束要晚於開始。兩個都沒填時一次指出來。 */
function validateRange(values: SyncFormValues): SyncFormErrors {
  const start = parseUtcInput(values.start);
  const end = parseUtcInput(values.end);
  if (start === null || end === null) {
    return compactErrors({
      start: start === null ? "回補需要開始時間。" : undefined,
      end: end === null ? "回補需要結束時間。" : undefined,
    });
  }
  return Date.parse(end) > Date.parse(start) ? {} : { end: "結束時間必須晚於開始時間。" };
}

/** 送出之前的檢查，規則與後端的 `SyncRequest` 一致，讓使用者不必等後端回 422 才知道哪裡漏填。 */
export function validateSyncForm(
  values: SyncFormValues,
  symbols: readonly MarketSymbol[],
): SyncFormErrors {
  const isMissingTimeframes = needsTimeframes(values) && values.timeframes.length === 0;

  return compactErrors({
    symbols: validateSymbols(selectSymbols(values, symbols)),
    dataTypes: values.dataTypes.length === 0 ? "請至少選擇一種資料類型。" : undefined,
    timeframes: isMissingTimeframes ? "同步 K 線時請至少選擇一個時間框架。" : undefined,
    ...(values.mode === "backfill" ? validateRange(values) : {}),
  });
}

export function hasErrors(errors: SyncFormErrors): boolean {
  return Object.keys(errors).length > 0;
}

/**
 * 把表單內容轉成 `POST /api/v1/market/sync` 的 body。
 * 資料類型與時間框架依固定的順序排列，與勾選的先後無關；增量模式不帶起訖時間。
 */
export function buildSyncRequest(
  values: SyncFormValues,
  symbols: readonly MarketSymbol[],
): SyncRequest {
  const selected = selectSymbols(values, symbols);
  const request: SyncRequest = {
    exchange: selected[0]?.exchange,
    symbols: selected.map((symbol) => symbol.symbol),
    timeframes: needsTimeframes(values)
      ? TIMEFRAMES.filter((timeframe) => values.timeframes.includes(timeframe))
      : [],
    data_types: SYNC_DATA_TYPES.filter((dataType) => values.dataTypes.includes(dataType)),
    mode: values.mode,
  };
  if (values.mode !== "backfill") {
    return request;
  }
  return {
    ...request,
    start: parseUtcInput(values.start) ?? undefined,
    end: parseUtcInput(values.end) ?? undefined,
  };
}
