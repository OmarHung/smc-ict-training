"use client";

import { useState } from "react";

import { ChoiceField } from "@/components/ChoiceField";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { DetailSection } from "@/components/DetailList";
import { FactList } from "@/components/FactList";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import { describeSplit } from "@/lib/setupLabels";
import type {
  CalibrationInfo,
  ClassificationMetrics,
  ClassificationReport,
  ClassificationSplit,
} from "@/types/training";

import { CalibrationCurve, type CurveSeries } from "./CalibrationCurve";
import { toCurvePoints, type CurvePoint } from "./calibrationGeometry";
import { VARIANT_LABELS } from "./ClassificationMetricsTables";
import { NoData, renderFigure, renderLabel } from "./metricCells";
import { orderSplits } from "./metricsRows";
import { formatMetric, formatOptionalCount, formatProbability, formatSignedMetric } from "./trainingFormat";
import { describeCalibration, describeClass } from "./trainingLabels";

/** 畫在圖上的兩組機率；基準是一個固定的機率，只有一格，不畫。 */
const CURVE_VARIANTS = ["uncalibrated", "calibrated"] as const;

type CurveVariant = (typeof CURVE_VARIANTS)[number];

/** 預設看測試集：校準器是用驗證集配適的，驗證集「校準後」的結果偏樂觀。 */
const DEFAULT_SPLIT = "test";

const SIGMOID_KIND = "sigmoid";

const SERIES_LABELS: Readonly<Record<CurveVariant, string>> = {
  uncalibrated: VARIANT_LABELS.uncalibrated,
  calibrated: `${VARIANT_LABELS.calibrated}（模型最後輸出的機率）`,
};

/** 這一段資料上有曲線可以畫的那幾組機率。 */
function listSeries(split: ClassificationSplit): CurveSeries[] {
  return CURVE_VARIANTS.map((id) => ({
    id,
    label: SERIES_LABELS[id],
    points: toCurvePoints(split[id]?.calibration_curve_tp ?? null),
  })).filter((series) => series.points.length > 0);
}

/** 校準曲線表格的一列：哪一組機率的第幾格。 */
interface BinRow {
  key: string;
  variant: CurveVariant;
  /** 依預測機率由小到大的第幾格（由 1 起算）。 */
  position: number;
  point: CurvePoint;
}

function listBinRows(series: readonly CurveSeries[]): BinRow[] {
  return series.flatMap(({ id, points }) =>
    points.map((point, index) => ({
      key: `${id}:${index}`,
      variant: id,
      position: index + 1,
      point,
    })),
  );
}

const BIN_COLUMNS: readonly DataTableColumn<BinRow>[] = [
  { id: "variant", header: "機率", render: (row) => renderLabel(VARIANT_LABELS[row.variant]) },
  {
    id: "position",
    header: "格",
    align: "right",
    render: (row) => renderFigure(formatCount(row.position)),
  },
  {
    id: "count",
    header: "樣本數",
    align: "right",
    render: (row) => renderFigure(formatOptionalCount(row.point.count)),
  },
  {
    id: "mean_predicted",
    header: "平均預測的停利機率",
    align: "right",
    render: (row) => renderFigure(formatProbability(row.point.meanPredicted)),
  },
  {
    id: "observed_rate",
    header: "實際停利的比例",
    align: "right",
    render: (row) => renderFigure(formatProbability(row.point.observedRate)),
  },
];

/** 校準分數表格的一列：校準前或校準後。 */
interface ScoreRow {
  variant: CurveVariant;
  metrics: ClassificationMetrics;
}

function listScoreRows(split: ClassificationSplit): ScoreRow[] {
  return CURVE_VARIANTS.flatMap((variant) => {
    const metrics = split[variant];
    return metrics === null ? [] : [{ variant, metrics }];
  });
}

function scoreColumn(
  id: string,
  header: string,
  read: (metrics: ClassificationMetrics) => number | null,
): DataTableColumn<ScoreRow> {
  return { id, header, align: "right", render: (row) => renderFigure(formatMetric(read(row.metrics))) };
}

const SCORE_COLUMNS: readonly DataTableColumn<ScoreRow>[] = [
  { id: "variant", header: "機率", render: (row) => renderLabel(VARIANT_LABELS[row.variant]) },
  scoreColumn("brier_tp", "Brier Score（停利）", (metrics) => metrics.brier_tp),
  scoreColumn("brier_multiclass", "Brier Score（三類）", (metrics) => metrics.brier_multiclass),
  scoreColumn("log_loss", "Log Loss", (metrics) => metrics.log_loss),
  scoreColumn("ece", "ECE（停利）", (metrics) => metrics.expected_calibration_error_tp),
  // 機率完全準確時 ECE 的期望值：ECE 與它差不多大時，看不出機率有沒有偏差
  scoreColumn("ece_noise", "ECE 的抽樣雜訊", (metrics) => metrics.calibration_noise_tp),
];

/** 校準器某一個類別的函式，寫成一行文字。 */
function describeRule(rule: NonNullable<CalibrationInfo["parameters"]>[string]): string {
  const kind = rule.kind ?? EMPTY_VALUE;
  if (rule.kind !== SIGMOID_KIND) {
    const nodes = rule.thresholds?.length ?? 0;
    return nodes === 0 ? kind : `${kind}，${formatCount(nodes)} 個節點`;
  }
  return `${kind}，斜率 ${formatSignedMetric(rule.slope)}，截距 ${formatSignedMetric(rule.intercept)}`;
}

/** 校準器是怎麼來的：方法、用哪一段資料配適，以及每個類別的參數。 */
function CalibratorFacts({ calibration }: { calibration: CalibrationInfo | null }) {
  if (calibration === null) {
    return <p className="text-muted">評估報告沒有校準器的資訊（沒有資料）。</p>;
  }
  const { method, fitted_on: fittedOn, parameters } = calibration;
  const rules = Object.entries(parameters ?? {});
  const hasInvertedRule = rules.some(
    ([, rule]) => rule.kind === SIGMOID_KIND && rule.slope !== null && rule.slope < 0,
  );

  return (
    <>
      <FactList
        facts={[
          { label: "校準方法", value: method === null ? EMPTY_VALUE : describeCalibration(method) },
          { label: "配適用的資料", value: fittedOn === null ? EMPTY_VALUE : describeSplit(fittedOn) },
        ]}
      />
      {rules.length > 0 && (
        <ul aria-label="校準器的參數" className="flex flex-col gap-1 text-small text-secondary">
          {rules.map(([name, rule]) => (
            <li key={name}>
              {describeClass(name)}：<span className="figure">{describeRule(rule)}</span>
            </li>
          ))}
        </ul>
      )}
      {hasInvertedRule && (
        <p className="text-small text-warning">
          有類別的斜率是負的：校準之後，原本分數越高的樣本，那個類別的機率反而越低，排序會被反過來。
        </p>
      )}
    </>
  );
}

type SplitCalibrationProps = {
  split: string;
  data: ClassificationSplit;
};

/** 一段資料上的校準曲線、每一格的數字，以及校準前後的分數。 */
function SplitCalibration({ split, data }: SplitCalibrationProps) {
  const series = listSeries(data);
  const splitLabel = describeSplit(split);

  if (series.length === 0) {
    return <NoData>{`評估報告沒有${splitLabel}的校準曲線（沒有資料）。`}</NoData>;
  }
  return (
    <>
      <div className="px-card">
        <CalibrationCurve series={series} splitLabel={splitLabel} />
      </div>
      <DataTable
        columns={BIN_COLUMNS}
        emptyMessage="這一段沒有校準曲線。"
        getRowKey={(row) => row.key}
        label={`${splitLabel}校準曲線的每一格`}
        minWidthClass="min-w-140"
        rows={listBinRows(series)}
        skeletonRowCount={0}
      />
      <DataTable
        columns={SCORE_COLUMNS}
        emptyMessage="這一段沒有校準的分數。"
        getRowKey={(row) => row.variant}
        label={`${splitLabel}校準前後的分數`}
        minWidthClass="min-w-140"
        rows={listScoreRows(data)}
        skeletonRowCount={0}
      />
    </>
  );
}

/**
 * 分類模型的校準：校準曲線（校準前與校準後畫在一起）、每一格的樣本數，
 * 以及 Brier Score、Log Loss 與 ECE。校準看的是停利的機率。
 */
export function CalibrationSection({ report }: { report: ClassificationReport }) {
  const splits = report.splits ?? {};
  const names = orderSplits(Object.keys(splits));
  const [chosen, setChosen] = useState<string | null>(null);
  const fallback = names.includes(DEFAULT_SPLIT) ? DEFAULT_SPLIT : names[0];
  const split = chosen !== null && names.includes(chosen) ? chosen : fallback;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <DetailSection className="px-card" title="校準 Calibration">
        <p className="text-small text-muted">
          把樣本依預測的停利機率分成幾格，比較每一格預測的平均與實際停利的比例。點越貼近對角線，機率越可信；Brier
          Score、Log Loss 與 ECE 都是越小越好。
        </p>
        <CalibratorFacts calibration={report.calibration} />
        {split !== undefined && (
          <ChoiceField
            legend="切分"
            name="calibration-split"
            onChange={setChosen}
            options={names.map((name) => ({ value: name, label: describeSplit(name) }))}
            selected={[split]}
            type="radio"
          />
        )}
      </DetailSection>
      {split === undefined ? (
        <NoData>評估報告沒有校準曲線（沒有資料）。</NoData>
      ) : (
        <SplitCalibration data={splits[split]} split={split} />
      )}
    </div>
  );
}
