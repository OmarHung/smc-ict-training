"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/components/Button";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { useRetryAnalysis } from "@/hooks/useRetryAnalysis";
import { toggleMember } from "@/lib/collections";
import { EMPTY_VALUE, formatCount, formatUtcDateTime, formatUtcMinute } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { ANALYSIS_RUN_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError, type ApiError } from "@/services/apiError";
import type { AnalysisRun } from "@/types/analysis";

import { AnalysisRunDetail } from "./AnalysisRunDetail";
import { canRetryRun, hasFinishedSuccessfully, listResultCounts } from "./analysisRuns";

/** 預設只列出最近的幾次分析，其餘的收在「顯示全部」後面。 */
const VISIBLE_RUN_LIMIT = 8;
const SKELETON_ROW_COUNT = 5;

const UNKNOWN = <span className="text-muted">{EMPTY_VALUE}</span>;

function detailId(run: AnalysisRun): string {
  return `analysis-run-${run.id}`;
}

/** 已處理的 K 線根數：完成時才寫入，之前的 0 不是真的 0。 */
function renderBars(run: AnalysisRun): ReactNode {
  if (!hasFinishedSuccessfully(run)) {
    return UNKNOWN;
  }
  return <span className="figure text-ink">{formatCount(run.bars_processed)}</span>;
}

/** 缺漏的 K 線：0 是正常的結果，用較暗的顏色；有缺漏時結果會受影響，所以上色。 */
function renderMissingBars(run: AnalysisRun): ReactNode {
  if (!hasFinishedSuccessfully(run)) {
    return UNKNOWN;
  }
  const color = run.missing_bars === 0 ? "text-muted" : "text-warning";
  return <span className={`figure ${color}`}>{formatCount(run.missing_bars)}</span>;
}

/** 明細以外的欄位，內容只跟分析本身有關。 */
const RUN_COLUMNS: readonly DataTableColumn<AnalysisRun>[] = [
  {
    id: "created_at",
    header: "建立時間",
    render: (run) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcDateTime(run.created_at)}
      </span>
    ),
  },
  {
    id: "symbol",
    header: "標的",
    render: (run) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{run.symbol}</span>
        <span className="figure block text-small text-muted">{run.exchange}</span>
      </>
    ),
  },
  {
    id: "timeframe",
    header: "時間框架",
    render: (run) => <span className="figure text-ink">{run.timeframe}</span>,
  },
  {
    id: "status",
    header: "狀態",
    render: (run) => <StatusBadge {...ANALYSIS_RUN_STATUS_PRESENTATION[run.status]} />,
  },
  { id: "bars", header: "已處理 K 線", align: "right", render: renderBars },
  { id: "missing", header: "缺漏", align: "right", render: renderMissingBars },
  {
    id: "analysed_until",
    header: "分析到 analysed_until",
    render: (run) =>
      run.analysed_until === null ? (
        UNKNOWN
      ) : (
        <span className="figure whitespace-nowrap text-secondary">
          {formatUtcMinute(run.analysed_until)}
        </span>
      ),
  },
  {
    id: "config",
    header: "設定指紋",
    render: (run) => (
      <>
        <span className="figure whitespace-nowrap text-secondary">{run.config_fingerprint}</span>
        <span className="block text-small whitespace-nowrap text-muted">
          規則 <span className="figure">{run.rule_version}</span>
        </span>
      </>
    ),
  },
];

/** 「重新執行」目前的狀態：哪一次分析的請求正在路上、哪一次被後端拒絕。 */
interface RetryState {
  /** 請求還沒有回應的那一次分析；沒有請求在路上時為 null。 */
  pendingRunId: string | null;
  /** 最近一次被拒絕的分析與後端回報的錯誤。 */
  failure: { runId: string; error: ApiError } | null;
  retry: (runId: string) => void;
}

/** 把 mutation 的狀態整理成畫面需要的樣子。 */
function useRetryState(): RetryState {
  const { mutate, variables, isPending, error } = useRetryAnalysis();
  const hasFailed = error !== null && variables !== undefined;

  return {
    pendingRunId: isPending && variables !== undefined ? variables : null,
    failure: hasFailed ? { runId: variables, error: toApiError(error) } : null,
    retry: mutate,
  };
}

type RetryButtonProps = {
  run: AnalysisRun;
  retryState: RetryState;
};

/** 失敗的分析可以用原本的設定與範圍再執行一次。有請求在路上時不能再按。 */
function RetryButton({ run, retryState }: RetryButtonProps) {
  const { pendingRunId, retry } = retryState;

  return (
    <Button disabled={pendingRunId !== null} onClick={() => retry(run.id)} variant="text">
      {pendingRunId === run.id ? "重新執行中…" : "重新執行"}
    </Button>
  );
}

/**
 * 最後一欄：失敗的分析有「重新執行」，每一列都有展開 / 收合。
 * 展開之後才向後端取得完整的設定與摘要。
 */
function buildActionColumn(
  expanded: ReadonlySet<string>,
  onToggle: (runId: string) => void,
  retryState: RetryState,
): DataTableColumn<AnalysisRun> {
  return {
    id: "detail",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (run) => {
      const isExpanded = expanded.has(run.id);
      return (
        <span className="inline-flex items-center gap-4">
          {canRetryRun(run) && <RetryButton retryState={retryState} run={run} />}
          <button
            aria-controls={detailId(run)}
            aria-expanded={isExpanded}
            className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
            onClick={() => onToggle(run.id)}
            type="button"
          >
            {isExpanded ? "收合" : "展開"}
          </button>
        </span>
      );
    },
  };
}

/** 各類結果的筆數，緊接在那一列的下方。 */
function ResultCounts({ run }: { run: AnalysisRun }) {
  const counts = listResultCounts(run.result_counts);
  if (counts.length === 0) {
    return null;
  }
  return (
    <ul
      aria-label="各類結果筆數"
      className="flex flex-wrap gap-x-4 gap-y-1 text-small text-muted"
    >
      {counts.map((count) => (
        <li className="whitespace-nowrap" key={count.key}>
          {count.label} <span className="figure text-secondary">{formatCount(count.count)}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * 主列下方的補充內容：失敗的原因、重新執行被拒絕的原因、各類結果的筆數，以及展開時的完整紀錄。
 * 都沒有就不佔一列。
 */
function renderRunExtras(
  run: AnalysisRun,
  isExpanded: boolean,
  retryError: ApiError | null,
): ReactNode {
  const hasCounts = run.result_counts !== null && Object.keys(run.result_counts).length > 0;
  if (run.error_message === null && retryError === null && !hasCounts && !isExpanded) {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      {run.error_message !== null && (
        <p className="rounded-chip bg-negative-bg px-3 py-2 text-small break-words text-negative">
          {run.error_message}
        </p>
      )}
      {retryError !== null && <SubmitError error={retryError} title="重新執行失敗" />}
      <ResultCounts run={run} />
      {isExpanded && <AnalysisRunDetail id={detailId(run)} run={run} />}
    </div>
  );
}

type PollingStatusProps = {
  runCount: number;
  isPolling: boolean;
};

/** 標題列右側：有分析在進行時說明正在自動更新，否則顯示清單裡有幾次分析。 */
function PollingStatus({ runCount, isPolling }: PollingStatusProps) {
  if (isPolling) {
    return <StatusBadge label="自動更新中" tone="warning" />;
  }
  if (runCount === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(runCount)}</span> 次
    </p>
  );
}

type AnalysisRunsPanelProps = {
  view: ResourceView<readonly AnalysisRun[]>;
  /** 清單裡有等待中或執行中的分析，而且輪詢正常運作。 */
  isPolling: boolean;
  onRetry: () => void;
  className?: string;
};

/**
 * 分析紀錄：每次分析的狀態、處理的 K 線、缺漏、分析到的時刻與設定指紋；
 * 下方是各類結果的筆數與失敗的原因，展開之後可以看完整的設定與摘要。
 * 失敗的分析可以重新執行；後端拒絕時，原因顯示在那一列的下方。
 */
export function AnalysisRunsPanel({ view, isPolling, onRetry, className }: AnalysisRunsPanelProps) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [isShowingAll, setIsShowingAll] = useState(false);
  const retryState = useRetryState();

  const handleToggle = (runId: string) => setExpanded((current) => toggleMember(current, runId));
  const columns = [...RUN_COLUMNS, buildActionColumn(expanded, handleToggle, retryState)];
  const retryErrorOf = (run: AnalysisRun) =>
    retryState.failure?.runId === run.id ? retryState.failure.error : null;

  return (
    <ResourceCard
      aside={(runs) => <PollingStatus isPolling={isPolling} runCount={runs.length} />}
      className={className}
      errorTitle="無法取得分析紀錄"
      onRetry={onRetry}
      title="分析紀錄 Runs"
      view={view}
    >
      {(runs) => (
        <>
          <DataTable
            columns={columns}
            emptyMessage="還沒有任何分析。用上方的表單建立第一個。"
            getRowKey={(run) => run.id}
            label="分析紀錄"
            minWidthClass="min-w-240"
            renderDetail={(run) => renderRunExtras(run, expanded.has(run.id), retryErrorOf(run))}
            rows={runs === null ? null : limitRows(runs, VISIBLE_RUN_LIMIT, isShowingAll)}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {runs !== null && (
            <RowLimitToggle
              isShowingAll={isShowingAll}
              limit={VISIBLE_RUN_LIMIT}
              onToggle={() => setIsShowingAll((current) => !current)}
              total={runs.length}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
