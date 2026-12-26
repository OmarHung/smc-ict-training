"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";

import { Button } from "@/components/Button";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { TimeRange } from "@/components/TimeRange";
import { useRetryBacktest } from "@/hooks/useRetryBacktest";
import { formatCount, formatUtcDateTime } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { BACKTEST_JOB_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError, type ApiError } from "@/services/apiError";
import type { BacktestJob } from "@/types/backtest";

import { describeBacktestStage } from "./backtestLabels";
import { backtestHref, canRetryBacktest, describeRetryAction } from "./backtests";
import { StrategySummaryTable } from "./StrategySummaryTable";

/** 預設只列出最近的幾個回測，其餘的收在「顯示全部」後面。 */
const VISIBLE_JOB_LIMIT = 8;
const SKELETON_ROW_COUNT = 4;

const LINK =
  "whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink";

/** 狀態、目前的階段，以及執行過幾次（只有重新執行過才值得說）。階段只有執行中與失敗的回測才有。 */
function renderStatus(job: BacktestJob): ReactNode {
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusBadge {...BACKTEST_JOB_STATUS_PRESENTATION[job.status]} />
      {job.stage !== null && (
        <span className="text-small whitespace-nowrap text-muted">
          階段：{describeBacktestStage(job.stage)}
        </span>
      )}
      {job.attempts > 1 && (
        <span className="text-small whitespace-nowrap text-muted">
          第 <span className="figure">{formatCount(job.attempts)}</span> 次執行
        </span>
      )}
    </span>
  );
}

/** 回測涵蓋的標的，一個一行，表格才放得下。 */
function renderSymbols(job: BacktestJob): ReactNode {
  return (
    <span className="figure block whitespace-nowrap text-secondary">
      {job.symbols.map((symbol) => (
        <span className="block" key={symbol}>
          {symbol}
        </span>
      ))}
    </span>
  );
}

/** 操作以外的欄位，內容只跟回測本身有關。 */
const JOB_COLUMNS: readonly DataTableColumn<BacktestJob>[] = [
  {
    id: "name",
    header: "名稱與建立時間",
    render: (job) => (
      <>
        <Link className={`figure ${LINK}`} href={backtestHref(job.id)}>
          {job.name}
        </Link>
        <span className="figure block text-small whitespace-nowrap text-muted">
          {formatUtcDateTime(job.created_at)}
        </span>
      </>
    ),
  },
  {
    id: "range",
    header: "範圍",
    render: (job) => <TimeRange end={job.range_end} start={job.range_start} />,
  },
  { id: "symbols", header: "標的", render: renderSymbols },
  { id: "status", header: "狀態", render: renderStatus },
];

/** 「重新執行」目前的狀態：哪一個回測的請求正在路上、哪一個被後端拒絕。 */
interface RetryState {
  /** 請求還沒有回應的那個回測；沒有請求在路上時為 null。 */
  pendingJobId: string | null;
  /** 最近一次被拒絕的回測與後端回報的錯誤。 */
  failure: { jobId: string; error: ApiError } | null;
  retry: (jobId: string) => void;
}

/** 把 mutation 的狀態整理成畫面需要的樣子。 */
function useRetryState(): RetryState {
  const { mutate, variables, isPending, error } = useRetryBacktest();
  const hasFailed = error !== null && variables !== undefined;

  return {
    pendingJobId: isPending && variables !== undefined ? variables : null,
    failure: hasFailed ? { jobId: variables, error: toApiError(error) } : null,
    retry: mutate,
  };
}

type RetryButtonProps = {
  job: BacktestJob;
  retryState: RetryState;
};

/** 還沒有成功的回測可以再執行一次。有請求在路上時不能再按。 */
function RetryButton({ job, retryState }: RetryButtonProps) {
  const { pendingJobId, retry } = retryState;
  const labels = describeRetryAction(job);

  return (
    <Button disabled={pendingJobId !== null} onClick={() => retry(job.id)} variant="text">
      {pendingJobId === job.id ? labels.busy : labels.idle}
    </Button>
  );
}

/** 最後一欄：還沒有成功的回測有重新執行；每個回測都可以進到它的明細。 */
function buildActionColumn(retryState: RetryState): DataTableColumn<BacktestJob> {
  return {
    id: "actions",
    header: "操作",
    align: "right",
    isPinned: true,
    render: (job) => (
      <span className="inline-flex items-center gap-4">
        {canRetryBacktest(job) && <RetryButton job={job} retryState={retryState} />}
        <Link aria-label={`檢視 ${job.name}`} className={LINK} href={backtestHref(job.id)}>
          檢視
        </Link>
      </span>
    ),
  };
}

/**
 * 主列下方的補充內容：每個策略的摘要（回測完成之後才有）、回測失敗的原因，
 * 以及重新執行被拒絕的原因。都沒有就不佔一列。
 */
function renderJobExtras(job: BacktestJob, retryError: ApiError | null): ReactNode {
  const hasResults = job.results.length > 0;
  if (!hasResults && job.error_message === null && retryError === null) {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      {hasResults && <StrategySummaryTable label={`${job.name} 的策略摘要`} results={job.results} />}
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

/** 標題列右側：有回測在進行時說明正在自動更新，否則顯示清單裡有幾個回測。 */
function PollingStatus({ jobCount, isPolling }: PollingStatusProps) {
  if (isPolling) {
    return <StatusBadge label="自動更新中" tone="warning" />;
  }
  if (jobCount === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(jobCount)}</span> 個回測
    </p>
  );
}

type BacktestJobsPanelProps = {
  view: ResourceView<readonly BacktestJob[]>;
  /** 清單裡有等待中或執行中的回測，而且輪詢正常運作。 */
  isPolling: boolean;
  onRetry: () => void;
  className?: string;
};

/**
 * 回測清單：名稱、範圍、標的、狀態與目前的階段；完成的回測下方並排列出每個策略的摘要，
 * 一眼就能比較（績效已扣除交易成本，包含樣本內交易的策略會標示出來）。
 * 還沒有成功的回測可以重新執行（後端拒絕時，原因顯示在那一列的下方）。
 */
export function BacktestJobsPanel({ view, isPolling, onRetry, className }: BacktestJobsPanelProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);
  const retryState = useRetryState();

  const columns = [...JOB_COLUMNS, buildActionColumn(retryState)];
  const retryErrorOf = (job: BacktestJob) =>
    retryState.failure?.jobId === job.id ? retryState.failure.error : null;

  return (
    <ResourceCard
      aside={(jobs) => <PollingStatus isPolling={isPolling} jobCount={jobs.length} />}
      className={className}
      errorTitle="無法取得回測"
      onRetry={onRetry}
      title="回測 Backtests"
      view={view}
    >
      {(jobs) => (
        <>
          <DataTable
            columns={columns}
            emptyMessage="還沒有任何回測。用「建立回測」表單開始第一個。"
            getRowKey={(job) => job.id}
            label="回測"
            minWidthClass="min-w-160"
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
