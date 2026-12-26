"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/components/Button";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { useRetryTraining } from "@/hooks/useRetryTraining";
import { formatCount, formatUtcDateTime } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { TRAINING_JOB_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError, type ApiError } from "@/services/apiError";
import type { TrainingJob } from "@/types/training";

import { canRetryJob, describeModel, describeRetryAction } from "./training";
import { describeAlgorithm, describeStage, describeTask } from "./trainingLabels";

/** 預設只列出最近的幾個工作，其餘的收在「顯示全部」後面。 */
const VISIBLE_JOB_LIMIT = 8;
const SKELETON_ROW_COUNT = 4;

const LINK_BUTTON =
  "cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink aria-pressed:decoration-accent";

/** 狀態與目前的階段。階段只有執行中與失敗的工作才有（失敗的停在出錯的那一步）。 */
function renderStatus(job: TrainingJob): ReactNode {
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusBadge {...TRAINING_JOB_STATUS_PRESENTATION[job.status]} />
      {job.stage !== null && (
        <span className="text-small whitespace-nowrap text-muted">
          階段：{describeStage(job.stage)}
        </span>
      )}
    </span>
  );
}

/** 操作以外的欄位，內容只跟工作本身有關。 */
const JOB_COLUMNS: readonly DataTableColumn<TrainingJob>[] = [
  {
    id: "created_at",
    header: "建立時間",
    render: (job) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcDateTime(job.created_at)}
      </span>
    ),
  },
  {
    id: "name",
    header: "模型名稱",
    render: (job) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{job.name}</span>
        <span className="block text-small whitespace-nowrap text-muted">
          {describeTask(job.task)} · {describeAlgorithm(job.algorithm)}
        </span>
      </>
    ),
  },
  {
    id: "dataset",
    header: "資料集",
    render: (job) => (
      <span className="figure whitespace-nowrap text-secondary">{describeModel(job.dataset)}</span>
    ),
  },
  { id: "status", header: "狀態與階段", render: renderStatus },
  {
    id: "attempts",
    header: "嘗試次數",
    align: "right",
    render: (job) => <span className="figure text-ink">{formatCount(job.attempts)}</span>,
  },
];

/** 「重新執行」目前的狀態：哪一個工作的請求正在路上、哪一個被後端拒絕。 */
interface RetryState {
  /** 請求還沒有回應的那個工作；沒有請求在路上時為 null。 */
  pendingJobId: string | null;
  /** 最近一次被拒絕的工作與後端回報的錯誤。 */
  failure: { jobId: string; error: ApiError } | null;
  retry: (jobId: string) => void;
}

/** 把 mutation 的狀態整理成畫面需要的樣子。 */
function useRetryState(): RetryState {
  const { mutate, variables, isPending, error } = useRetryTraining();
  const hasFailed = error !== null && variables !== undefined;

  return {
    pendingJobId: isPending && variables !== undefined ? variables : null,
    failure: hasFailed ? { jobId: variables, error: toApiError(error) } : null,
    retry: mutate,
  };
}

type RetryButtonProps = {
  job: TrainingJob;
  retryState: RetryState;
};

/** 還沒有成功的工作可以再執行一次。有請求在路上時不能再按。 */
function RetryButton({ job, retryState }: RetryButtonProps) {
  const { pendingJobId, retry } = retryState;
  const labels = describeRetryAction(job);

  return (
    <Button disabled={pendingJobId !== null} onClick={() => retry(job.id)} variant="text">
      {pendingJobId === job.id ? labels.busy : labels.idle}
    </Button>
  );
}

/** 最後一欄：還沒有成功的工作有重新執行，成功的可以跳到它訓練出來的模型。 */
function buildActionColumn(
  selectedModelId: string | null,
  onSelectModel: (modelId: string) => void,
  retryState: RetryState,
): DataTableColumn<TrainingJob> {
  return {
    id: "actions",
    header: "操作",
    align: "right",
    isPinned: true,
    render: (job) => {
      const modelId = job.model_id;
      const isSelected = modelId !== null && modelId === selectedModelId;
      return (
        <span className="inline-flex items-center gap-4">
          {canRetryJob(job) && <RetryButton job={job} retryState={retryState} />}
          {modelId !== null && (
            <button
              aria-pressed={isSelected}
              className={LINK_BUTTON}
              onClick={() => onSelectModel(modelId)}
              type="button"
            >
              {isSelected ? "檢視中" : "檢視模型"}
            </button>
          )}
        </span>
      );
    },
  };
}

/** 主列下方的補充內容：訓練失敗的原因，以及重新執行被拒絕的原因。都沒有就不佔一列。 */
function renderJobExtras(job: TrainingJob, retryError: ApiError | null): ReactNode {
  if (job.error_message === null && retryError === null) {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      {job.error_message !== null && (
        <p className="rounded-chip bg-negative-bg px-3 py-2 text-small break-words text-negative">
          {job.error_message}
        </p>
      )}
      {retryError !== null && <SubmitError error={retryError} title="重新執行失敗" />}
    </div>
  );
}

type PollingStatusProps = {
  jobCount: number;
  isPolling: boolean;
};

/** 標題列右側：有訓練在進行時說明正在自動更新，否則顯示清單裡有幾個工作。 */
function PollingStatus({ jobCount, isPolling }: PollingStatusProps) {
  if (isPolling) {
    return <StatusBadge label="自動更新中" tone="warning" />;
  }
  if (jobCount === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(jobCount)}</span> 個工作
    </p>
  );
}

type TrainingJobsPanelProps = {
  view: ResourceView<readonly TrainingJob[]>;
  /** 清單裡有等待中或訓練中的工作，而且輪詢正常運作。 */
  isPolling: boolean;
  /** 正在看明細的模型；沒有選的時候為 null。 */
  selectedModelId: string | null;
  onSelectModel: (modelId: string) => void;
  onRetry: () => void;
  className?: string;
};

/**
 * 訓練工作清單：模型名稱、資料集、狀態與目前的階段；下方是訓練失敗的原因。
 * 還沒有成功的工作可以重新執行（後端拒絕時，原因顯示在那一列的下方）；成功的可以跳到它的模型。
 */
export function TrainingJobsPanel({
  view,
  isPolling,
  selectedModelId,
  onSelectModel,
  onRetry,
  className,
}: TrainingJobsPanelProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);
  const retryState = useRetryState();

  const columns = [...JOB_COLUMNS, buildActionColumn(selectedModelId, onSelectModel, retryState)];
  const retryErrorOf = (job: TrainingJob) =>
    retryState.failure?.jobId === job.id ? retryState.failure.error : null;

  return (
    <ResourceCard
      aside={(jobs) => <PollingStatus isPolling={isPolling} jobCount={jobs.length} />}
      className={className}
      errorTitle="無法取得訓練工作"
      onRetry={onRetry}
      title="訓練工作 Training Jobs"
      view={view}
    >
      {(jobs) => (
        <>
          <DataTable
            columns={columns}
            emptyMessage="還沒有任何訓練工作。用「建立訓練工作」表單開始第一個。"
            getRowKey={(job) => job.id}
            label="訓練工作"
            minWidthClass="min-w-200"
            renderDetail={(job) => renderJobExtras(job, retryErrorOf(job))}
            rows={jobs === null ? null : limitRows(jobs, VISIBLE_JOB_LIMIT, isShowingAll)}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {jobs !== null && (
            <RowLimitToggle
              isShowingAll={isShowingAll}
              limit={VISIBLE_JOB_LIMIT}
              onToggle={() => setIsShowingAll((current) => !current)}
              total={jobs.length}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
