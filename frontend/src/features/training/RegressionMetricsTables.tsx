import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { describeSplit } from "@/lib/setupLabels";
import type { RegressionMetrics, RegressionReport } from "@/types/training";

import { NoData, renderFigure, renderLabel, renderVerdict } from "./metricCells";
import {
  describeIntervalVerdict,
  listRegressionComparisons,
  listRegressionRows,
  type RegressionComparisonRow,
  type RegressionRow,
  type RegressionSource,
} from "./metricsRows";
import {
  formatInterval,
  formatMetric,
  formatOptionalCount,
  formatSignedMetric,
} from "./trainingFormat";
import { describeTarget } from "./trainingLabels";

const SOURCE_LABELS: Readonly<Record<RegressionSource, string>> = {
  model: "模型",
  baseline: "基準",
};

function metricColumn(
  id: string,
  header: string,
  read: (metrics: RegressionMetrics) => number | null,
  format: (value: number | null) => string = formatMetric,
): DataTableColumn<RegressionRow> {
  return { id, header, align: "right", render: (row) => renderFigure(format(read(row.metrics))) };
}

const METRIC_COLUMNS: readonly DataTableColumn<RegressionRow>[] = [
  { id: "split", header: "切分", render: (row) => renderLabel(describeSplit(row.split)) },
  { id: "target", header: "目標", render: (row) => renderLabel(describeTarget(row.target)) },
  { id: "source", header: "來源", render: (row) => renderLabel(SOURCE_LABELS[row.source]) },
  metricColumn("count", "樣本數", (metrics) => metrics.count, formatOptionalCount),
  metricColumn("mean_actual", "實際的平均", (metrics) => metrics.mean_actual, formatSignedMetric),
  metricColumn(
    "mean_predicted",
    "預測的平均",
    (metrics) => metrics.mean_predicted,
    formatSignedMetric,
  ),
  metricColumn("mae", "MAE", (metrics) => metrics.mae),
  metricColumn("rmse", "RMSE", (metrics) => metrics.rmse),
  metricColumn("r2", "R²", (metrics) => metrics.r2, formatSignedMetric),
  metricColumn("spearman", "Spearman", (metrics) => metrics.spearman, formatSignedMetric),
];

/**
 * Expected R 模型在各段資料上、每一個目標的指標：模型與基準（訓練集的平均）排在相鄰的列。
 * MAE 與 RMSE 越小越好。
 */
export function RegressionMetricsTable({ report }: { report: RegressionReport }) {
  const rows = listRegressionRows(report);
  if (rows.length === 0) {
    return <NoData>評估報告沒有各切分的指標（沒有資料）。</NoData>;
  }
  return (
    <DataTable
      columns={METRIC_COLUMNS}
      emptyMessage="評估報告沒有各切分的指標（沒有資料）。"
      getRowKey={(row) => row.key}
      label="各切分的指標"
      minWidthClass="min-w-260"
      rows={rows}
      skeletonRowCount={0}
    />
  );
}

const COMPARISON_COLUMNS: readonly DataTableColumn<RegressionComparisonRow>[] = [
  { id: "split", header: "切分", render: (row) => renderLabel(describeSplit(row.split)) },
  { id: "target", header: "目標", render: (row) => renderLabel(describeTarget(row.target)) },
  {
    id: "squared_error_improvement",
    header: "平方誤差的改善（95% 區間）",
    align: "right",
    render: (row) => renderFigure(formatInterval(row.comparison.squared_error_improvement)),
  },
  {
    id: "squared_error_verdict",
    header: "平方誤差的結論",
    render: (row) =>
      renderVerdict(describeIntervalVerdict(row.comparison.squared_error_improvement)),
  },
  {
    id: "mae_improvement",
    header: "絕對誤差的改善（95% 區間）",
    align: "right",
    render: (row) => renderFigure(formatInterval(row.comparison.mae_improvement)),
  },
  {
    id: "mae_verdict",
    header: "絕對誤差的結論",
    render: (row) => renderVerdict(describeIntervalVerdict(row.comparison.mae_improvement)),
  },
  {
    id: "mae_skill",
    header: "MAE Skill",
    align: "right",
    render: (row) => renderFigure(formatSignedMetric(row.comparison.mae_skill)),
  },
];

/**
 * 每一個目標上模型與基準的比較。
 * 「改善」是每筆樣本「基準的誤差 − 模型的誤差」的平均：整個區間都大於 0 才算比基準好。
 */
export function RegressionComparisonTable({ report }: { report: RegressionReport }) {
  const rows = listRegressionComparisons(report);
  if (rows.length === 0) {
    return <NoData>評估報告沒有與基準的比較（沒有資料）。</NoData>;
  }
  return (
    <DataTable
      columns={COMPARISON_COLUMNS}
      emptyMessage="評估報告沒有與基準的比較（沒有資料）。"
      getRowKey={(row) => row.key}
      label="與基準比較"
      minWidthClass="min-w-260"
      rows={rows}
      skeletonRowCount={0}
    />
  );
}
