import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";
import { EMPTY_VALUE, formatFixed, formatUtcMinute } from "@/lib/format";
import { describeDirection, describeOutcome } from "@/lib/setupLabels";
import type { Prediction, TrainingTask } from "@/types/training";

import { renderFigure } from "./metricCells";
import { formatOptionalR, formatProbability } from "./trainingFormat";

const BARS_FRACTION_DIGITS = 1;

/** 展開的明細在頁面上的 id，給展開按鈕的 `aria-controls` 用。 */
export function predictionDetailId(prediction: Prediction): string {
  return `model-prediction-${prediction.setup_id}`;
}

function text(value: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{value}</span>;
}

function figureColumn(
  id: string,
  header: string,
  format: (prediction: Prediction) => string,
): DataTableColumn<Prediction> {
  return { id, header, align: "right", render: (prediction) => renderFigure(format(prediction)) };
}

/** 這筆 Setup 是什麼：成立當下就知道的資訊。 */
const SETUP_COLUMNS: readonly DataTableColumn<Prediction>[] = [
  {
    id: "detected_at",
    header: "成立時間",
    render: (prediction) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcMinute(prediction.detected_at)}
      </span>
    ),
  },
  {
    id: "symbol",
    header: "標的",
    render: (prediction) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{prediction.symbol}</span>
        <span className="figure block text-small text-muted">{prediction.timeframe}</span>
      </>
    ),
  },
  {
    id: "definition",
    header: "定義",
    render: (prediction) => (
      <span className="figure whitespace-nowrap text-secondary">{prediction.definition}</span>
    ),
  },
  {
    id: "direction",
    header: "方向",
    render: (prediction) => text(describeDirection(prediction.direction)),
  },
];

/** 機率欄位名稱後面的註記（「（校準後）」或「（未校準）」）；停利類別可能與其他兩個不同。 */
export type ProbabilitySuffixes = {
  suffix: string;
  tpSuffix: string;
};

/** 分類模型的輸出：停利 / 停損 / 逾時的機率。欄位名稱標明是校準後的還是未校準的。 */
function buildProbabilityColumns({
  suffix,
  tpSuffix,
}: ProbabilitySuffixes): DataTableColumn<Prediction>[] {
  return [
    figureColumn("probability_tp", `停利機率${tpSuffix}`, (row) =>
      formatProbability(row.probability_tp),
    ),
    figureColumn("probability_sl", `停損機率${suffix}`, (row) => formatProbability(row.probability_sl)),
    figureColumn("probability_timeout", `逾時機率${suffix}`, (row) =>
      formatProbability(row.probability_timeout),
    ),
  ];
}

/** Expected R 模型的輸出：四個目標各自的預測值。 */
const EXPECTATION_COLUMNS: readonly DataTableColumn<Prediction>[] = [
  figureColumn("expected_r", "Expected R", (row) => formatOptionalR(row.expected_r)),
  figureColumn("expected_mfe_r", "預期 MFE", (row) => formatOptionalR(row.expected_mfe_r)),
  figureColumn("expected_mae_r", "預期 MAE", (row) => formatOptionalR(row.expected_mae_r)),
  figureColumn("expected_bars_held", "預期持有 K 線數", (row) =>
    row.expected_bars_held === null
      ? EMPTY_VALUE
      : formatFixed(row.expected_bars_held, BARS_FRACTION_DIGITS),
  ),
];

/** Setup 成立之後才發生的結果（事後資訊）：只供對照，欄位名稱上直接標明。 */
const ACTUAL_COLUMNS: readonly DataTableColumn<Prediction>[] = [
  {
    id: "actual_outcome",
    header: "實際結果（事後）",
    render: (prediction) => text(describeOutcome(prediction.actual.outcome)),
  },
  figureColumn("actual_r", "實際淨 R（事後）", (row) => formatOptionalR(row.actual.realized_r_net)),
];

/**
 * 預測表格的欄位，依模型的種類而不同。
 *
 * @param suffixes 機率欄位名稱後面的註記
 */
export function buildPredictionColumns(
  task: TrainingTask,
  suffixes: ProbabilitySuffixes,
): DataTableColumn<Prediction>[] {
  const outputs =
    task === "classification" ? buildProbabilityColumns(suffixes) : EXPECTATION_COLUMNS;
  return [...SETUP_COLUMNS, ...outputs, ...ACTUAL_COLUMNS];
}

/** 最後一欄：展開 / 收合這筆預測的明細。 */
export function buildPredictionDetailColumn(
  expanded: ReadonlySet<string>,
  onToggle: (setupId: string) => void,
): DataTableColumn<Prediction> {
  return {
    id: "detail",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (prediction) => {
      const isExpanded = expanded.has(prediction.setup_id);
      return (
        <button
          aria-controls={isExpanded ? predictionDetailId(prediction) : undefined}
          aria-expanded={isExpanded}
          className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
          onClick={() => onToggle(prediction.setup_id)}
          type="button"
        >
          {isExpanded ? "收合" : "展開"}
        </button>
      );
    },
  };
}
