"use client";

import type { ReactNode } from "react";

import { Card } from "@/components/Card";
import { DetailSection } from "@/components/DetailList";
import { ErrorState } from "@/components/ErrorState";
import { FactList, type Fact } from "@/components/FactList";
import { StaleNotice } from "@/components/StaleNotice";
import { useModelMetrics } from "@/hooks/useModels";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { describeSplit } from "@/lib/setupLabels";
import type { BaselineInfo, ModelMetrics } from "@/types/training";

import { CalibrationSection } from "./CalibrationSection";
import {
  ClassificationComparisonTable,
  ClassificationMetricsTable,
} from "./ClassificationMetricsTables";
import { orderSplits, orderTargets } from "./metricsRows";
import { RegressionComparisonTable, RegressionMetricsTable } from "./RegressionMetricsTables";
import { SelectionSection } from "./SelectionSection";
import { formatProbability, formatSignedMetric } from "./trainingFormat";
import { describeClass, describeTarget } from "./trainingLabels";

const TITLE = "評估報告 Evaluation";

/** 基準的種類（backend 的評估報告）。 */
const BASELINE_KIND_LABELS: Readonly<Record<string, string>> = {
  class_prior: "訓練集裡各類別的比例 class_prior",
  calibrated_class_prior:
    "同一套流程、沒有特徵：訓練集的比例經過同樣的校準 calibrated_class_prior",
  training_mean: "訓練集裡各目標的平均 training_mean",
};

/** 基準用了哪些資料；其餘的值是切分的代碼。 */
const BASELINE_DATA_LABELS: Readonly<Record<string, string>> = {
  "train+validation": "訓練集的比例，再用驗證集校準",
};

/** 分類的三個類別顯示的順序。 */
const CLASS_ORDER: readonly string[] = ["tp", "sl", "timeout"];

function listSampleFacts(counts: ModelMetrics["sample_counts"]): Fact[] {
  const entries = counts ?? {};
  return orderSplits(Object.keys(entries)).map((split) => ({
    label: describeSplit(split),
    value: `${formatCount(entries[split])} 筆`,
  }));
}

/** 基準是什麼：它永遠預測同一組機率（分類）或同一個值（Expected R）。 */
function listBaselineFacts(baseline: BaselineInfo): Fact[] {
  const { kind, fitted_on: fittedOn } = baseline;
  const probabilities = baseline.probabilities ?? {};
  const values = baseline.values ?? {};
  const trainShares = baseline.train_probabilities ?? {};
  const orderClasses = (entries: Readonly<Record<string, number>>): string[] => [
    ...CLASS_ORDER.filter((name) => name in entries),
    ...Object.keys(entries).filter((name) => !CLASS_ORDER.includes(name)),
  ];
  const classes = orderClasses(probabilities);
  // 沒有校準的模型，基準回答的就是訓練集的比例，不重複列一次
  const showsTrainShares = kind !== "class_prior";

  return [
    { label: "基準的種類", value: kind === null ? EMPTY_VALUE : (BASELINE_KIND_LABELS[kind] ?? kind) },
    {
      label: "配適用的資料",
      value:
        fittedOn === null
          ? EMPTY_VALUE
          : (BASELINE_DATA_LABELS[fittedOn] ?? describeSplit(fittedOn)),
    },
    ...classes.map((name) => ({
      label: `基準的機率：${describeClass(name)}`,
      value: formatProbability(probabilities[name]),
    })),
    ...(showsTrainShares ? orderClasses(trainShares) : []).map((name) => ({
      label: `訓練集的比例：${describeClass(name)}`,
      value: formatProbability(trainShares[name]),
    })),
    ...orderTargets(Object.keys(values)).map((target) => ({
      label: `基準的預測：${describeTarget(target)}`,
      value: formatSignedMetric(values[target]),
    })),
  ];
}

/** 訓練、驗證、測試各用了幾筆樣本，以及拿來比較的基準。 */
function SamplesAndBaseline({ report }: { report: ModelMetrics }) {
  const samples = listSampleFacts(report.sample_counts);

  return (
    <>
      <DetailSection className="px-card" title="樣本數 Samples">
        {samples.length === 0 ? (
          <p className="text-muted">評估報告沒有各切分的樣本數（沒有資料）。</p>
        ) : (
          <FactList facts={samples} />
        )}
      </DetailSection>
      <DetailSection className="px-card" title="基準 Baseline">
        <p className="text-small text-muted">
          基準不看任何特徵，對每一筆樣本都給同一個預測。模型要在測試集上明確比它準，才算學到東西。
        </p>
        {report.baseline === null ? (
          <p className="text-muted">評估報告沒有基準的資訊（沒有資料）。</p>
        ) : (
          <FactList facts={listBaselineFacts(report.baseline)} />
        )}
      </DetailSection>
    </>
  );
}

type TableSectionProps = {
  title: string;
  note: string;
  children: ReactNode;
};

/** 內容是表格的一段：標題與說明對齊卡片的內距，表格自己貼齊卡片的邊。 */
function TableSection({ title, note, children }: TableSectionProps) {
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <h3 className="px-card text-small font-medium text-ink">{title}</h3>
      <p className="px-card text-small text-muted">{note}</p>
      {children}
    </div>
  );
}

const METRICS_TITLE = "各切分的指標 Metrics";
const COMPARISON_TITLE = "與基準比較 vs Baseline";
const COMPARISON_NOTE =
  "「改善」是每筆樣本「基準的損失 − 模型的損失」的平均，括號內是 95% 信賴區間。整個區間都大於 0 才算比基準好；區間包含 0 就是沒有證據顯示模型比基準好。";

/** 依模型的種類顯示對應的指標：分類看機率的損失與校準，Expected R 看每個目標的誤差。 */
function ReportBody({ report }: { report: ModelMetrics }) {
  const isClassification = report.task === "classification";

  return (
    <div className="flex flex-col gap-6 pb-card">
      <SamplesAndBaseline report={report} />
      <TableSection
        note={
          isClassification
            ? "校準前、校準後與基準排在相鄰的列。校準器是用驗證集配適的，所以驗證集「校準後」的數字偏樂觀；訓練集的數字只用來看模型有沒有過度配適。結論請看測試集。"
            : "模型與基準排在相鄰的列。訓練集的數字只用來看模型有沒有過度配適；結論請看測試集。"
        }
        title={METRICS_TITLE}
      >
        {isClassification ? (
          <ClassificationMetricsTable report={report} />
        ) : (
          <RegressionMetricsTable report={report} />
        )}
      </TableSection>
      <TableSection note={COMPARISON_NOTE} title={COMPARISON_TITLE}>
        {isClassification ? (
          <ClassificationComparisonTable report={report} />
        ) : (
          <RegressionComparisonTable report={report} />
        )}
      </TableSection>
      {isClassification && <CalibrationSection report={report} />}
      <SelectionSection selection={report.selection} />
    </div>
  );
}

/**
 * 一個模型的評估報告（`GET /models/{id}/metrics`）：各段資料上的指標、與基準的比較、
 * 校準曲線與依分數排序的結果。報告裡缺少的部分各自說明沒有資料，不填入任何數字。
 */
export function ModelMetricsPanel({ modelId }: { modelId: string }) {
  const query = useModelMetrics(modelId);
  const view = toResourceView(query, "keep");

  return (
    <Card isBusy={view.kind === "loading"} title={TITLE}>
      {view.kind === "loading" && (
        <p className="px-card pb-card text-muted" role="status">
          正在讀取評估報告…
        </p>
      )}
      {view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得評估報告"
        />
      )}
      {view.kind === "ready" && <ReportBody report={view.data} />}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
