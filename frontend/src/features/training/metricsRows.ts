import type { StatusPresentation } from "@/lib/status";
import {
  PREDICTION_SPLITS,
  type BootstrapInterval,
  type ClassificationComparison,
  type ClassificationMetrics,
  type ClassificationReport,
  type RegressionComparison,
  type RegressionMetrics,
  type RegressionReport,
} from "@/types/training";

/**
 * 把評估報告整理成表格的一列一列。報告裡缺少的部分（null）不產生列；
 * 整份報告沒有切分時回傳空陣列，由畫面說明沒有資料。
 */

/** Expected R 模型的目標顯示的順序：淨 R 是結論看的那一個，放最前面。 */
const TARGET_ORDER: readonly string[] = ["realized_r_net", "mfe_r", "mae_r", "bars_held"];

/** 認得的排在前面（照 `order`），不認得的照原本的順序接在後面。 */
function orderCodes(codes: readonly string[], order: readonly string[]): string[] {
  const known = order.filter((code) => codes.includes(code));
  const unknown = codes.filter((code) => !order.includes(code));
  return [...known, ...unknown];
}

/** 切分一律照訓練、驗證、測試的順序。 */
export function orderSplits(splits: readonly string[]): string[] {
  return orderCodes(splits, PREDICTION_SPLITS);
}

export function orderTargets(targets: readonly string[]): string[] {
  return orderCodes(targets, TARGET_ORDER);
}

/** 分類模型同一段資料上的三組數字：校準前、校準後（模型最後輸出的機率）與基準。 */
export const CLASSIFICATION_VARIANTS = ["uncalibrated", "calibrated", "baseline"] as const;

export type ClassificationVariant = (typeof CLASSIFICATION_VARIANTS)[number];

export interface ClassificationRow {
  key: string;
  split: string;
  variant: ClassificationVariant;
  metrics: ClassificationMetrics;
}

/** 每一段切分的校準前、校準後與基準，並排成相鄰的列。沒有做校準的模型沒有「校準後」那一列。 */
export function listClassificationRows(report: ClassificationReport): ClassificationRow[] {
  const splits = report.splits ?? {};
  return orderSplits(Object.keys(splits)).flatMap((split) =>
    CLASSIFICATION_VARIANTS.flatMap((variant) => {
      const metrics = splits[split][variant];
      return metrics === null ? [] : [{ key: `${split}:${variant}`, split, variant, metrics }];
    }),
  );
}

export interface ClassificationComparisonRow {
  split: string;
  comparison: ClassificationComparison;
}

/** 每一段切分上模型（最後輸出的機率）與基準的比較。 */
export function listClassificationComparisons(
  report: ClassificationReport,
): ClassificationComparisonRow[] {
  const splits = report.splits ?? {};
  return orderSplits(Object.keys(splits)).flatMap((split) => {
    const { comparison } = splits[split];
    return comparison === null ? [] : [{ split, comparison }];
  });
}

export const REGRESSION_SOURCES = ["model", "baseline"] as const;

export type RegressionSource = (typeof REGRESSION_SOURCES)[number];

export interface RegressionRow {
  key: string;
  split: string;
  target: string;
  source: RegressionSource;
  metrics: RegressionMetrics;
}

/** 每一段切分、每一個目標的模型與基準，並排成相鄰的列。 */
export function listRegressionRows(report: RegressionReport): RegressionRow[] {
  const splits = report.splits ?? {};
  return orderSplits(Object.keys(splits)).flatMap((split) =>
    orderTargets(Object.keys(splits[split])).flatMap((target) =>
      REGRESSION_SOURCES.flatMap((source) => {
        const metrics = splits[split][target][source];
        const key = `${split}:${target}:${source}`;
        return metrics === null ? [] : [{ key, split, target, source, metrics }];
      }),
    ),
  );
}

export interface RegressionComparisonRow {
  key: string;
  split: string;
  target: string;
  comparison: RegressionComparison;
}

/** 每一段切分、每一個目標上模型與基準的比較。 */
export function listRegressionComparisons(report: RegressionReport): RegressionComparisonRow[] {
  const splits = report.splits ?? {};
  return orderSplits(Object.keys(splits)).flatMap((split) =>
    orderTargets(Object.keys(splits[split])).flatMap((target) => {
      const { comparison } = splits[split][target];
      return comparison === null ? [] : [{ key: `${split}:${target}`, split, target, comparison }];
    }),
  );
}

/**
 * 一項「基準的損失 − 模型的損失」的結論。照後端的判定（整個區間都大於 0 才算比基準好）；
 * 區間包含 0 時直接說沒有比基準好。報告沒有結論時回傳 null，畫面顯示破折號。
 */
export function describeIntervalVerdict(
  interval: BootstrapInterval | null,
): StatusPresentation | null {
  if (interval === null || interval.is_better === null) {
    return null;
  }
  if (interval.is_better) {
    return { label: "比基準好", tone: "positive" };
  }
  if (interval.high !== null && interval.high < 0) {
    return { label: "比基準差", tone: "negative" };
  }
  return { label: "沒有比基準好", tone: "warning" };
}
