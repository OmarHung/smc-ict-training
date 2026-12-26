"use client";

import { useState } from "react";

import { Card } from "@/components/Card";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ErrorState } from "@/components/ErrorState";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { SelectField } from "@/components/SelectField";
import { StaleNotice } from "@/components/StaleNotice";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { TRAINING_TASKS, type Model, type TrainingOptions, type TrainingTask } from "@/types/training";

import { ActiveModels } from "./ActiveModels";
import { buildModelColumns } from "./modelColumns";
import { describeTask } from "./trainingLabels";

/** 預設只列出最近的幾個模型，其餘的收在「顯示全部」後面。 */
const VISIBLE_MODEL_LIMIT = 10;
const SKELETON_ROW_COUNT = 4;

const TASK_OPTIONS = TRAINING_TASKS.map((task) => ({ value: task, label: describeTask(task) }));

/** 表格上方的說明：每個數字是怎麼來的、怎樣才算比基準好。 */
const READING_NOTE =
  "每個數字都是在測試集上算的。「改善」是每筆樣本「基準的損失 − 模型的損失」的平均，括號內是 95% 信賴區間：整個區間都大於 0 才算比基準好，區間包含 0 就是沒有證據顯示模型比基準好。比基準好只代表機率或預測比較準，不代表可以獲利。「啟用檢查」是模型登錄當下的結果；啟用時後端會再檢查一次（包含訓練流程與套件的版本），以模型明細裡的為準。";

/** 最後一欄：選一個模型來看明細。 */
function buildDetailColumn(
  selectedId: string | null,
  onSelect: (modelId: string) => void,
): DataTableColumn<Model> {
  return {
    id: "detail",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (model) => {
      const isSelected = model.id === selectedId;
      return (
        <button
          aria-pressed={isSelected}
          className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink aria-pressed:decoration-accent"
          onClick={() => onSelect(model.id)}
          type="button"
        >
          {isSelected ? "檢視中" : "檢視"}
        </button>
      );
    },
  };
}

type ModelCountProps = {
  view: ResourceView<readonly Model[]>;
};

/** 標題列右側：清單裡有幾個模型。 */
function ModelCount({ view }: ModelCountProps) {
  if (view.kind !== "ready" || view.data.length === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(view.data.length)}</span> 個模型
    </p>
  );
}

type ModelsPanelProps = {
  /** 符合篩選條件的模型。 */
  view: ResourceView<readonly Model[]>;
  /** 使用中的模型，與篩選條件無關。 */
  activeView: ResourceView<readonly Model[]>;
  /** 訓練的設定，用來標出測試集少於啟用門檻的模型；還沒有取得時為 null。 */
  options: TrainingOptions | null;
  /** 只看哪一種模型；空字串表示全部。 */
  taskFilter: TrainingTask | "";
  /** 正在看明細的模型；沒有選的時候為 null。 */
  selectedId: string | null;
  onTaskFilterChange: (task: TrainingTask | "") => void;
  onSelect: (modelId: string) => void;
  onRetry: () => void;
  onRetryActive: () => void;
};

type ModelsTableProps = Pick<
  ModelsPanelProps,
  "view" | "options" | "taskFilter" | "selectedId" | "onSelect" | "onRetry"
>;

/** 模型清單的表格：取得失敗時是錯誤說明與重試，模型很多時先列出最近的幾個。 */
function ModelsTable({ view, options, taskFilter, selectedId, onSelect, onRetry }: ModelsTableProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);
  const models = view.kind === "ready" ? view.data : null;

  if (view.kind === "error") {
    return (
      <ErrorState
        error={view.error}
        lastSuccessAt={view.lastSuccessAt}
        onRetry={onRetry}
        title="無法取得模型清單"
      />
    );
  }
  return (
    <>
      <DataTable
        columns={[...buildModelColumns(options), buildDetailColumn(selectedId, onSelect)]}
        emptyMessage={
          taskFilter === ""
            ? "還沒有任何模型。訓練工作完成之後，模型會出現在這裡。"
            : "沒有這一種模型。"
        }
        getRowKey={(model) => model.id}
        label="模型版本"
        minWidthClass="min-w-340"
        rows={models === null ? null : limitRows(models, VISIBLE_MODEL_LIMIT, isShowingAll)}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
      {models !== null && (
        <RowLimitToggle
          isShowingAll={isShowingAll}
          limit={VISIBLE_MODEL_LIMIT}
          onToggle={() => setIsShowingAll((current) => !current)}
          total={models.length}
        />
      )}
    </>
  );
}

/**
 * 比較模型版本：每一種模型目前使用中的是哪一個，以及各版本在測試集上的數字。
 * 篩選由後端執行。沒有比基準好、樣本太少或沒有通過啟用檢查的模型都直接標示出來。
 */
export function ModelsPanel(props: ModelsPanelProps) {
  const { view, activeView, taskFilter, onTaskFilterChange, onSelect, onRetryActive } = props;

  return (
    <Card aside={<ModelCount view={view} />} isBusy={view.kind === "loading"} title="模型版本 Models">
      <ActiveModels onRetry={onRetryActive} onSelect={onSelect} view={activeView} />
      <div className="flex flex-col gap-3 px-card pb-4">
        <div className="flex">
          <SelectField
            emptyLabel="全部"
            label="模型的種類"
            onChange={onTaskFilterChange}
            options={TASK_OPTIONS}
            value={taskFilter}
          />
        </div>
        <p className="text-small text-muted">{READING_NOTE}</p>
      </div>
      <ModelsTable
        onRetry={props.onRetry}
        onSelect={onSelect}
        options={props.options}
        selectedId={props.selectedId}
        taskFilter={taskFilter}
        view={view}
      />
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
