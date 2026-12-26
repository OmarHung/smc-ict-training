import { EMPTY_VALUE, formatCount, formatFixed } from "@/lib/format";
import { formatR } from "@/lib/setupFacts";

/**
 * 評估報告裡的數字怎麼顯示。報告裡缺少的值（null）一律顯示破折號，不用 0 代替。
 */

/** 損失、ECE 這類指標固定四位小數：模型與基準常常只差在第三、四位。 */
const METRIC_FRACTION_DIGITS = 4;
const PERCENT = 100;
const PROBABILITY_FRACTION_DIGITS = 1;
const BYTES_PER_UNIT = 1024;
const FILE_SIZE_FRACTION_DIGITS = 1;

export function formatMetric(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatFixed(value, METRIC_FRACTION_DIGITS);
}

/** 有方向的指標（與基準的差距、SHAP 的貢獻）：正值加上正號。 */
export function formatSignedMetric(value: number | null): string {
  if (value === null) {
    return EMPTY_VALUE;
  }
  const sign = value > 0 ? "+" : "";
  return `${sign}${formatFixed(value, METRIC_FRACTION_DIGITS)}`;
}

/** 機率或比例（0 到 1）顯示成百分比，固定一位小數。 */
export function formatProbability(value: number | null): string {
  return value === null
    ? EMPTY_VALUE
    : `${formatFixed(value * PERCENT, PROBABILITY_FRACTION_DIGITS)}%`;
}

/** 平均與信賴區間的三個數字；報告裡可能缺少。 */
export interface IntervalValues {
  mean: number | null;
  low: number | null;
  high: number | null;
}

/** 平均與信賴區間：`+0.0328（-0.0066 ～ +0.0831）`。三個數字缺任何一個都不顯示。 */
export function formatInterval(interval: IntervalValues | null): string {
  if (interval === null) {
    return EMPTY_VALUE;
  }
  const { mean, low, high } = interval;
  if (mean === null || low === null || high === null) {
    return EMPTY_VALUE;
  }
  return `${formatSignedMetric(mean)}（${formatSignedMetric(low)} ～ ${formatSignedMetric(high)}）`;
}

export function formatOptionalCount(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatCount(value);
}

/** 以風險為單位的值；沒有成交的 Setup 沒有 R。 */
export function formatOptionalR(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatR(value);
}

/** 檔案大小，用放得下的最大單位（B、KB、MB）。 */
export function formatFileSize(bytes: number): string {
  if (bytes < BYTES_PER_UNIT) {
    return `${formatCount(bytes)} B`;
  }
  const kilobytes = bytes / BYTES_PER_UNIT;
  if (kilobytes < BYTES_PER_UNIT) {
    return `${formatFixed(kilobytes, FILE_SIZE_FRACTION_DIGITS)} KB`;
  }
  return `${formatFixed(kilobytes / BYTES_PER_UNIT, FILE_SIZE_FRACTION_DIGITS)} MB`;
}
