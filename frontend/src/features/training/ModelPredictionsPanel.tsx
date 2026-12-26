"use client";

import { useState } from "react";

import { Card } from "@/components/Card";
import { ChoiceField } from "@/components/ChoiceField";
import { DataTable } from "@/components/DataTable";
import { ErrorState } from "@/components/ErrorState";
import { Pagination } from "@/components/Pagination";
import { StaleNotice } from "@/components/StaleNotice";
import { useModelMetrics, useModelPredictions } from "@/hooks/useModels";
import { toggleMember } from "@/lib/collections";
import { toResourceView } from "@/lib/resourceView";
import { describeSplit } from "@/lib/setupLabels";
import {
  PREDICTION_SPLITS,
  type ModelDetail,
  type Prediction,
  type PredictionSplit,
} from "@/types/training";

import {
  buildPredictionColumns,
  buildPredictionDetailColumn,
  predictionDetailId,
} from "./predictionColumns";
import { PredictionDetail } from "./PredictionDetail";
import {
  buildPredictionQuery,
  DEFAULT_PREDICTION_SPLIT,
  describeProbabilityKind,
  PREDICTION_PAGE_SIZE,
  type ProbabilityKind,
  readTpRule,
} from "./predictionQuery";
import { readCalibrationMethod } from "./training";

const SKELETON_ROW_COUNT = 5;

const SPLIT_OPTIONS = PREDICTION_SPLITS.map((split) => ({
  value: split,
  label: describeSplit(split),
}));

const SPLIT_HINT =
  "只有測試集是模型與校準器都沒看過的資料；訓練集與驗證集的預測只用來對照，不能當成模型的表現。";

const ACTUAL_NOTE =
  "「實際結果」與「實際淨 R」是 Setup 成立之後才發生的（事後資訊），只供對照，模型預測時看不到。清單依排序分數由高到低排列。";

/** 看哪一段、目前的頁數與展開的列。換一段時回到第一頁，展開的列也收起來。 */
function usePredictionTable() {
  const [split, setSplit] = useState<PredictionSplit>(DEFAULT_PREDICTION_SPLIT);
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());

  const changeSplit = (next: PredictionSplit) => {
    setSplit(next);
    setOffset(0);
    setExpanded(new Set());
  };
  const toggleRow = (setupId: string) => setExpanded((current) => toggleMember(current, setupId));

  return { split, offset, expanded, changeSplit, setOffset, toggleRow };
}

/** 模型輸出的是什麼：分類是三種結果的機率（標明是否校準），Expected R 是各目標的預測值。 */
function describeOutputs(model: ModelDetail, kind: ProbabilityKind): string {
  if (model.task !== "classification") {
    return "模型輸出的是各目標的預測值，單位是 R（持有 K 線數除外）。這是模型的估計，不是保證的結果。";
  }
  return `模型輸出的是停利、停損、逾時三種結果的機率。${kind.note}`;
}

/**
 * 這個模型的機率是哪一種。校準方法記在模型的設定裡；停利類別實際套用的函式在評估報告裡
 * （與評估報告的卡片共用同一份查詢）。報告還沒回來或取不到時，只依校準方法判斷。
 */
function useProbabilityKind(model: ModelDetail): ProbabilityKind {
  const metrics = useModelMetrics(model.id);
  return describeProbabilityKind(
    readCalibrationMethod(model.spec),
    readTpRule(metrics.data?.calibration),
  );
}

type PredictionTableState = ReturnType<typeof usePredictionTable>;

type PredictionRowsProps = {
  model: ModelDetail;
  kind: ProbabilityKind;
  table: PredictionTableState;
  /** 這一頁的預測；還在載入時為 null。 */
  rows: readonly Prediction[] | null;
};

/** 預測的表格：欄位依模型的種類而不同，展開的列下方是那一筆的明細。 */
function PredictionRows({ model, kind, table, rows }: PredictionRowsProps) {
  const columns = [
    ...buildPredictionColumns(model.task, kind),
    buildPredictionDetailColumn(table.expanded, table.toggleRow),
  ];
  const renderDetail = (prediction: Prediction) =>
    table.expanded.has(prediction.setup_id) ? (
      <PredictionDetail
        id={predictionDetailId(prediction)}
        prediction={prediction}
        task={model.task}
        suffixes={kind}
        tpCalibration={kind.tpCalibration}
        unit={model.explanation.unit}
      />
    ) : null;

  return (
    <DataTable
      columns={columns}
      emptyMessage={`這個模型在${describeSplit(table.split)}沒有任何預測。`}
      getRowKey={(prediction) => prediction.setup_id}
      label="預測"
      minWidthClass="min-w-260"
      renderDetail={renderDetail}
      rows={rows}
      skeletonRowCount={SKELETON_ROW_COUNT}
    />
  );
}

/**
 * 一個模型的預測（`GET /models/{id}/predictions`）：可以換訓練、驗證、測試三段，分頁由後端處理。
 * 展開一列可以看這筆的分數；測試集的樣本另外有各特徵的貢獻。
 */
export function ModelPredictionsPanel({ model }: { model: ModelDetail }) {
  const table = usePredictionTable();
  const query = useModelPredictions(model.id, buildPredictionQuery(table.split, table.offset));
  const kind = useProbabilityKind(model);
  const view = toResourceView(query, "keep");
  const page = view.kind === "ready" ? view.data : null;

  return (
    <Card isBusy={view.kind === "loading" || query.isPlaceholderData} title="預測 Predictions">
      <div className="flex flex-col gap-3 px-card pb-4">
        <ChoiceField
          hint={SPLIT_HINT}
          legend="切分 Split"
          name="prediction-split"
          onChange={table.changeSplit}
          options={SPLIT_OPTIONS}
          selected={[table.split]}
          type="radio"
        />
        <p className="text-small text-muted">{describeOutputs(model, kind)}</p>
        <p className="text-small text-muted">{ACTUAL_NOTE}</p>
      </div>
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這個模型的預測"
        />
      ) : (
        <PredictionRows
          kind={kind}
          model={model}
          rows={page === null ? null : page.data}
          table={table}
        />
      )}
      {page !== null && (
        <Pagination
          isUpdating={query.isPlaceholderData}
          meta={page.meta}
          onChange={table.setOffset}
          pageSize={PREDICTION_PAGE_SIZE}
          rowCount={page.data.length}
        />
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
