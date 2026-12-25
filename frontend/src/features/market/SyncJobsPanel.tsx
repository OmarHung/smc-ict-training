"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { TimeRange } from "@/components/TimeRange";
import { EMPTY_VALUE, formatCount, formatUtcDateTime } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { SYNC_JOB_STATUS_PRESENTATION } from "@/lib/status";
import type { SyncJob } from "@/types/market";

import { labelFor, SYNC_DATA_TYPE_LABELS, SYNC_MODE_LABELS } from "./labels";

/** 預設只列出最近的幾個工作，其餘的收在「顯示全部」後面。 */
const VISIBLE_JOB_LIMIT = 8;
const SKELETON_ROW_COUNT = 5;

function rowCount(count: number) {
  return <span className="figure text-secondary">{formatCount(count)}</span>;
}

const COLUMNS: readonly DataTableColumn<SyncJob>[] = [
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
    id: "symbol",
    header: "標的",
    render: (job) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{job.symbol}</span>
        <span className="figure block text-small text-muted">
          {job.timeframe ?? EMPTY_VALUE} · {job.exchange}
        </span>
      </>
    ),
  },
  {
    id: "data_type",
    header: "資料類型",
    render: (job) => (
      <span className="whitespace-nowrap text-secondary">
        {labelFor(SYNC_DATA_TYPE_LABELS, job.data_type)}
      </span>
    ),
  },
  {
    id: "mode",
    header: "模式",
    render: (job) => (
      <span className="whitespace-nowrap text-secondary">
        {labelFor(SYNC_MODE_LABELS, job.mode)}
      </span>
    ),
  },
  {
    id: "status",
    header: "狀態",
    render: (job) => <StatusBadge {...SYNC_JOB_STATUS_PRESENTATION[job.status]} />,
  },
  {
    id: "range",
    header: "區間",
    render: (job) => <TimeRange end={job.range_end} start={job.range_start} />,
  },
  { id: "fetched", header: "抓取", align: "right", render: (job) => rowCount(job.rows_fetched) },
  { id: "inserted", header: "新增", align: "right", render: (job) => rowCount(job.rows_inserted) },
  { id: "updated", header: "更新", align: "right", render: (job) => rowCount(job.rows_updated) },
  {
    id: "rejected",
    header: "拒絕",
    align: "right",
    render: (job) => (
      <span className={`figure ${job.rows_rejected === 0 ? "text-muted" : "text-negative"}`}>
        {formatCount(job.rows_rejected)}
      </span>
    ),
  },
];

/** 工作失敗時，後端記錄的錯誤訊息顯示在那一列的下方。 */
function renderJobError(job: SyncJob) {
  if (job.error_message === null) {
    return null;
  }
  return (
    <p className="rounded-chip bg-negative-bg px-3 py-2 text-small break-words text-negative">
      {job.error_message}
    </p>
  );
}

type PollingStatusProps = {
  jobCount: number;
  isPolling: boolean;
};

/** 標題列右側：有工作在進行時說明正在自動更新，否則顯示工作數量。 */
function PollingStatus({ jobCount, isPolling }: PollingStatusProps) {
  if (isPolling) {
    return <StatusBadge label="自動更新中" tone="warning" />;
  }
  if (jobCount === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(jobCount)}</span> 個
    </p>
  );
}

type SyncJobsPanelProps = {
  view: ResourceView<readonly SyncJob[]>;
  /** 清單裡有等待中或執行中的工作，而且輪詢正常運作。 */
  isPolling: boolean;
  onRetry: () => void;
  className?: string;
};

/** 同步工作清單：每個工作的狀態、模式、區間與處理的筆數；失敗的工作會附上錯誤訊息。 */
export function SyncJobsPanel({ view, isPolling, onRetry, className }: SyncJobsPanelProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);

  return (
    <ResourceCard
      aside={(jobs) => <PollingStatus isPolling={isPolling} jobCount={jobs.length} />}
      className={className}
      errorTitle="無法取得同步工作"
      onRetry={onRetry}
      title="同步工作 Sync Jobs"
      view={view}
    >
      {(jobs) => (
        <>
          <DataTable
            columns={COLUMNS}
            emptyMessage="還沒有任何同步工作。用上方的表單建立第一個。"
            getRowKey={(job) => job.id}
            label="同步工作"
            minWidthClass="min-w-240"
            renderDetail={renderJobError}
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
