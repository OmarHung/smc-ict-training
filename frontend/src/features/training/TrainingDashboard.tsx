"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { Card } from "@/components/Card";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { useDatasetVersions } from "@/hooks/useDatasets";
import { useModels } from "@/hooks/useModels";
import {
  hasActiveTrainingJobs,
  TRAINING_QUERY_KEYS,
  useRefreshWhenTrainingSettles,
  useTrainingJobs,
  useTrainingOptions,
} from "@/hooks/useTraining";
import { toResourceView } from "@/lib/resourceView";
import type { ModelQuery, TrainingTask } from "@/types/training";

import { ModelDetail } from "./ModelDetail";
import { ModelsPanel } from "./ModelsPanel";
import { describeTraining } from "./training";
import { TrainingForm } from "./TrainingForm";
import { TrainingJobsPanel } from "./TrainingJobsPanel";

/** 使用中的模型另外查詢，不受清單的篩選條件影響。 */
const ACTIVE_MODELS_QUERY: ModelQuery = { isActive: true };
const ALL_MODELS_QUERY: ModelQuery = {};

/** 還沒有選模型時，明細的位置顯示的說明。 */
function ChooseModelHint() {
  return (
    <Card title="模型明細 Model">
      <p className="px-card pb-card text-muted">
        在模型版本按「檢視」，或在訓練工作按「檢視模型」，這裡會顯示那個模型的評估報告、校準曲線、模型解釋、預測與來源，也可以在這裡啟用或停用它。
      </p>
    </Card>
  );
}

/** 選了模型就是它的完整內容；還沒有選時是一段說明。 */
function SelectedModel({ modelId }: { modelId: string | null }) {
  const container = useRef<HTMLDivElement>(null);

  // 明細在頁面最下方：選了模型就把它捲進畫面並把焦點移過去，
  // 否則按了「檢視」畫面上看不出任何變化（鍵盤與螢幕閱讀器也不知道內容出現在哪裡）。
  useEffect(() => {
    if (modelId !== null) {
      container.current?.scrollIntoView({ block: "start" });
      container.current?.focus({ preventScroll: true });
    }
  }, [modelId]);

  return (
    <div className="focus:outline-none" data-testid="selected-model" ref={container} tabIndex={-1}>
      {modelId === null ? (
        <ChooseModelHint />
      ) : (
        // 換模型時整個重來：預測的切分、頁數與啟用的確認都不帶到另一個模型。
        <ModelDetail key={modelId} modelId={modelId} />
      )}
    </div>
  );
}

/**
 * 這一頁讀的資料。重新整理失敗時繼續顯示先前的內容，並標示沒有更新。
 *
 * @param taskFilter 模型清單只看哪一種模型；空字串表示全部
 */
function useTrainingPage(taskFilter: TrainingTask | "") {
  const queryClient = useQueryClient();
  const jobsQuery = useTrainingJobs();
  const optionsQuery = useTrainingOptions();
  const datasetsQuery = useDatasetVersions();
  const modelsQuery = useModels(taskFilter === "" ? ALL_MODELS_QUERY : { task: taskFilter });
  const activeModelsQuery = useModels(ACTIVE_MODELS_QUERY);
  const jobs = toResourceView(jobsQuery, "keep");

  const isTrainingActive = jobs.kind === "ready" && hasActiveTrainingJobs(jobs.data);
  useRefreshWhenTrainingSettles(isTrainingActive);

  return {
    jobs,
    options: toResourceView(optionsQuery, "keep"),
    datasets: toResourceView(datasetsQuery, "keep"),
    models: toResourceView(modelsQuery, "keep"),
    activeModels: toResourceView(activeModelsQuery, "keep"),
    /** 清單裡有等待中或訓練中的工作，而且輪詢正常運作。 */
    isPolling: isTrainingActive && jobs.kind === "ready" && jobs.refreshError === null,
    retryJobs: () => void jobsQuery.refetch(),
    retryOptions: () => void optionsQuery.refetch(),
    retryDatasets: () => void datasetsQuery.refetch(),
    retryModels: () => void modelsQuery.refetch(),
    retryActiveModels: () => void activeModelsQuery.refetch(),
    refreshAll: () => {
      void queryClient.invalidateQueries({ queryKey: TRAINING_QUERY_KEYS.all });
      void datasetsQuery.refetch();
    },
  };
}

/**
 * 模型訓練頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「訓練到哪裡了、訓練出來的模型有沒有比基準好、現在用的是哪一個」：
 * 訓練工作與建立表單在上面，中間是各模型版本在測試集上的數字，選了模型之後下面是它的完整內容。
 * 畫面上的每個值都來自後端 API；取不到時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function TrainingDashboard() {
  // 模型清單的篩選與正在看哪一個模型只是這一頁的畫面狀態；離開頁面就不保留。
  const [taskFilter, setTaskFilter] = useState<TrainingTask | "">("");
  const [selectedModelId, setSelectedModelId] = useState<string | null>(null);
  const page = useTrainingPage(taskFilter);
  const { options } = page;

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={page.refreshAll} />}
        summary={describeTraining(page.jobs)}
        title="模型訓練 Model Training"
      />
      {/* 與其他頁面相同的 12 欄格線：訓練工作 8 欄、表單 4 欄。 */}
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <TrainingJobsPanel
          className="xl:col-span-8"
          isPolling={page.isPolling}
          onRetry={page.retryJobs}
          onSelectModel={setSelectedModelId}
          selectedModelId={selectedModelId}
          view={page.jobs}
        />
        <TrainingForm
          className="xl:col-span-4"
          datasetsView={page.datasets}
          onRetryDatasets={page.retryDatasets}
          onRetryOptions={page.retryOptions}
          optionsView={options}
        />
      </div>
      <ModelsPanel
        activeView={page.activeModels}
        onRetry={page.retryModels}
        onRetryActive={page.retryActiveModels}
        onSelect={setSelectedModelId}
        onTaskFilterChange={setTaskFilter}
        options={options.kind === "ready" ? options.data : null}
        selectedId={selectedModelId}
        taskFilter={taskFilter}
        view={page.models}
      />
      <SelectedModel modelId={selectedModelId} />
    </div>
  );
}
