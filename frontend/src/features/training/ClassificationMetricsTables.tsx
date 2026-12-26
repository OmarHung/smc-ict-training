import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { describeSplit } from "@/lib/setupLabels";
import type { ClassificationMetrics, ClassificationReport } from "@/types/training";

import { NoData, renderFigure, renderLabel, renderVerdict } from "./metricCells";
import {
  describeIntervalVerdict,
  listClassificationComparisons,
  listClassificationRows,
  type ClassificationComparisonRow,
  type ClassificationRow,
  type ClassificationVariant,
} from "./metricsRows";
import {
  formatInterval,
  formatMetric,
  formatOptionalCount,
  formatProbability,
  formatSignedMetric,
} from "./trainingFormat";

/** 同一段資料上的三組機率。「校準後」是模型最後輸出的機率。 */
export const VARIANT_LABELS: Readonly<Record<ClassificationVariant, string>> = {
  uncalibrated: "校準前",
  calibrated: "校準後",
  baseline: "基準",
};

function metricColumn(
  id: string,
  header: string,
  read: (metrics: ClassificationMetrics) => number | null,
  format: (value: number | null) => string = formatMetric,
): DataTableColumn<ClassificationRow> {
  return { id, header, align: "right", render: (row) => renderFigure(format(read(row.metrics))) };
}

const METRIC_COLUMNS: readonly DataTableColumn<ClassificationRow>[] = [
  { id: "split", header: "切分", render: (row) => renderLabel(describeSplit(row.split)) },
  { id: "variant", header: "機率", render: (row) => renderLabel(VARIANT_LABELS[row.variant]) },
  metricColumn("count", "樣本數", (metrics) => metrics.count, formatOptionalCount),
  metricColumn("log_loss", "Log Loss", (metrics) => metrics.log_loss),
  metricColumn("brier_multiclass", "Brier（三類）", (metrics) => metrics.brier_multiclass),
  metricColumn("brier_tp", "Brier（停利）", (metrics) => metrics.brier_tp),
  metricColumn("ece", "ECE（停利）", (metrics) => metrics.expected_calibration_error_tp),
  metricColumn("roc_auc", "ROC AUC（停利）", (metrics) => metrics.roc_auc_tp),
  metricColumn("pr_auc", "PR AUC（停利）", (metrics) => metrics.pr_auc_tp),
  metricColumn("accuracy", "Accuracy", (metrics) => metrics.accuracy, formatProbability),
  metricColumn("tp_rate", "實際停利的比例", (metrics) => metrics.tp_rate, formatProbability),
  metricColumn(
    "mean_predicted_tp",
    "平均預測的停利機率",
    (metrics) => metrics.mean_predicted_tp,
    formatProbability,
  ),
];

/**
 * 分類模型在訓練、驗證、測試三段資料上的指標：校準前、校準後與基準排在相鄰的列，方便對照。
 * 損失（Log Loss、Brier）與 ECE 越小越好。
 */
export function ClassificationMetricsTable({ report }: { report: ClassificationReport }) {
  const rows = listClassificationRows(report);
  if (rows.length === 0) {
    return <NoData>評估報告沒有各切分的指標（沒有資料）。</NoData>;
  }
  return (
    <DataTable
      columns={METRIC_COLUMNS}
      emptyMessage="評估報告沒有各切分的指標（沒有資料）。"
      getRowKey={(row) => row.key}
      label="各切分的指標"
      minWidthClass="min-w-300"
      rows={rows}
      skeletonRowCount={0}
    />
  );
}

const COMPARISON_COLUMNS: readonly DataTableColumn<ClassificationComparisonRow>[] = [
  { id: "split", header: "切分", render: (row) => renderLabel(describeSplit(row.split)) },
  {
    id: "log_loss_improvement",
    header: "Log Loss 的改善（95% 區間）",
    align: "right",
    render: (row) => renderFigure(formatInterval(row.comparison.log_loss_improvement)),
  },
  {
    id: "log_loss_verdict",
    header: "Log Loss 的結論",
    render: (row) => renderVerdict(describeIntervalVerdict(row.comparison.log_loss_improvement)),
  },
  {
    id: "brier_improvement",
    header: "Brier 的改善（95% 區間）",
    align: "right",
    render: (row) => renderFigure(formatInterval(row.comparison.brier_improvement)),
  },
  {
    id: "brier_verdict",
    header: "Brier 的結論",
    render: (row) => renderVerdict(describeIntervalVerdict(row.comparison.brier_improvement)),
  },
  {
    id: "log_loss_skill",
    header: "Log Loss Skill",
    align: "right",
    render: (row) => renderFigure(formatSignedMetric(row.comparison.log_loss_skill)),
  },
  {
    id: "brier_skill",
    header: "Brier Skill",
    align: "right",
    render: (row) => renderFigure(formatSignedMetric(row.comparison.brier_skill)),
  },
];

/**
 * 模型最後輸出的機率與基準（訓練集的類別比例）的比較。
 * 「改善」是每筆樣本「基準的損失 − 模型的損失」的平均：整個區間都大於 0 才算比基準好。
 */
export function ClassificationComparisonTable({ report }: { report: ClassificationReport }) {
  const rows = listClassificationComparisons(report);
  if (rows.length === 0) {
    return <NoData>評估報告沒有與基準的比較（沒有資料）。</NoData>;
  }
  return (
    <DataTable
      columns={COMPARISON_COLUMNS}
      emptyMessage="評估報告沒有與基準的比較（沒有資料）。"
      getRowKey={(row) => row.split}
      label="與基準比較"
      minWidthClass="min-w-260"
      rows={rows}
      skeletonRowCount={0}
    />
  );
}
