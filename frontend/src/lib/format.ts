/** 沒有值可以顯示時使用的符號：缺值一律顯示破折號，不用 0 或空白代替。 */
export const EMPTY_VALUE = "—";

const LATENCY_FORMATTER = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const COUNT_FORMATTER = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/** 規格與數量最多顯示的小數位數，足以完整呈現交易所的 tick size 與 lot size。 */
const MAX_DECIMAL_PLACES = 8;

const DECIMAL_FORMATTER = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: MAX_DECIMAL_PLACES,
});

const ISO_DATE_LENGTH = 10;
const ISO_TIME_START = 11;
const ISO_MINUTE_END = 16;
const ISO_TIME_END = 19;

/** 延遲毫秒數，固定一位小數（例如 `1.2`、`1,234.5`），單位由畫面另外標示。 */
export function formatLatencyMs(latencyMs: number): string {
  return Number.isFinite(latencyMs) ? LATENCY_FORMATTER.format(latencyMs) : EMPTY_VALUE;
}

/** 筆數：整數加上千分位（例如 `103,295`）。 */
export function formatCount(count: number): string {
  return Number.isFinite(count) ? COUNT_FORMATTER.format(count) : EMPTY_VALUE;
}

/** 一般的數值：加上千分位，小數照實顯示、不補零（例如 `0.01`、`8,828.6651`）。 */
export function formatDecimal(value: number): string {
  return Number.isFinite(value) ? DECIMAL_FORMATTER.format(value) : EMPTY_VALUE;
}

/**
 * 固定小數位數的數值（例如價格依 tick size 顯示成 `49,456.30`）。
 * 四捨五入之後是 0 的負數顯示成 `0.00`，不顯示 `-0.00`。
 */
export function formatFixed(value: number, fractionDigits: number): string {
  if (!Number.isFinite(value)) {
    return EMPTY_VALUE;
  }
  return value.toLocaleString("en-US", {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
    signDisplay: "negative",
  });
}

function toIsoString(value: string | number): string | null {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/**
 * 把時間格式化成 `YYYY-MM-DD HH:mm:ss UTC`。
 * 平台的時間一律以 UTC 顯示並標明時區，避免與交易所的 K 線時間混淆。
 *
 * @param value ISO 8601 字串或 epoch 毫秒數
 */
export function formatUtcDateTime(value: string | number): string {
  const iso = toIsoString(value);
  if (iso === null) {
    return EMPTY_VALUE;
  }
  return `${iso.slice(0, ISO_DATE_LENGTH)} ${iso.slice(ISO_TIME_START, ISO_TIME_END)} UTC`;
}

/** 精確到分鐘：`YYYY-MM-DD HH:mm UTC`。K 線的開盤、收盤時間都對齊整分鐘，不需要秒。 */
export function formatUtcMinute(value: string | number): string {
  const iso = toIsoString(value);
  if (iso === null) {
    return EMPTY_VALUE;
  }
  return `${iso.slice(0, ISO_DATE_LENGTH)} ${iso.slice(ISO_TIME_START, ISO_MINUTE_END)} UTC`;
}

/** 只取時間的部分：`HH:mm:ss UTC`。 */
export function formatUtcTime(value: string | number): string {
  const iso = toIsoString(value);
  return iso === null ? EMPTY_VALUE : `${iso.slice(ISO_TIME_START, ISO_TIME_END)} UTC`;
}

const SHORT_RUN_ID_LENGTH = 8;

/** 分析編號（UUID）的前 8 碼，畫面上用來分辨是哪一次分析。 */
export function shortRunId(runId: string): string {
  return runId.slice(0, SHORT_RUN_ID_LENGTH);
}
