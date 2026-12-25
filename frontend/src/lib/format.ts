/** 沒有值可以顯示時使用的符號：缺值一律顯示破折號，不用 0 或空白代替。 */
export const EMPTY_VALUE = "—";

const LATENCY_FORMATTER = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const ISO_DATE_LENGTH = 10;
const ISO_TIME_START = 11;
const ISO_TIME_END = 19;

/** 延遲毫秒數，固定一位小數（例如 `1.2`、`1,234.5`），單位由畫面另外標示。 */
export function formatLatencyMs(latencyMs: number): string {
  return Number.isFinite(latencyMs) ? LATENCY_FORMATTER.format(latencyMs) : EMPTY_VALUE;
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

/** 只取時間的部分：`HH:mm:ss UTC`。 */
export function formatUtcTime(value: string | number): string {
  const iso = toIsoString(value);
  return iso === null ? EMPTY_VALUE : `${iso.slice(ISO_TIME_START, ISO_TIME_END)} UTC`;
}
