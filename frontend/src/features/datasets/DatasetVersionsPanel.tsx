"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/components/Button";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { TimeRange } from "@/components/TimeRange";
import { useRetryDatasetBuild } from "@/hooks/useRetryDatasetBuild";
import { EMPTY_VALUE, formatCount, formatUtcDateTime } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { DATASET_STATUS_PRESENTATION, QUALITY_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError, type ApiError } from "@/services/apiError";
import type { DatasetVersion } from "@/types/dataset";

import { canRetryDataset, describeRetryAction, isDatasetBuilt } from "./datasets";

/** 預設只列出最近的幾個版本，其餘的收在「顯示全部」後面。 */
const VISIBLE_VERSION_LIMIT = 8;
const SKELETON_ROW_COUNT = 4;

const UNKNOWN = <span className="text-muted">{EMPTY_VALUE}</span>;

/** 一行一個代碼（標的、定義），表格才放得下。 */
function CodeLines({ codes }: { codes: readonly string[] }) {
  return (
    <span className="figure block text-secondary">
      {codes.map((code) => (
        <span className="block whitespace-nowrap" key={code}>
          {code}
        </span>
      ))}
    </span>
  );
}

/** Setup 數與樣本數：建好時才寫入，之前的 0 不是真的 0。 */
function renderCount(version: DatasetVersion, count: number): ReactNode {
  if (!isDatasetBuilt(version)) {
    return UNKNOWN;
  }
  return <span className="figure text-ink">{formatCount(count)}</span>;
}

/** 明細與操作以外的欄位，內容只跟版本本身有關。 */
const VERSION_COLUMNS: readonly DataTableColumn<DatasetVersion>[] = [
  {
    id: "created_at",
    header: "建立時間",
    render: (version) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcDateTime(version.created_at)}
      </span>
    ),
  },
  {
    id: "name",
    header: "資料集",
    render: (version) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{version.name}</span>
        <span className="figure block text-small whitespace-nowrap text-muted">
          v{version.version} · {version.exchange}
        </span>
      </>
    ),
  },
  {
    id: "status",
    header: "狀態",
    render: (version) => <StatusBadge {...DATASET_STATUS_PRESENTATION[version.status]} />,
  },
  { id: "symbols", header: "標的", render: (version) => <CodeLines codes={version.symbols} /> },
  {
    id: "range",
    header: "範圍",
    render: (version) => <TimeRange end={version.range_end} start={version.range_start} />,
  },
  {
    id: "definitions",
    header: "Setup 定義",
    render: (version) => <CodeLines codes={version.definitions} />,
  },
  {
    id: "setups",
    header: "Setup 數",
    align: "right",
    render: (version) => renderCount(version, version.setup_count),
  },
  {
    id: "samples",
    header: "樣本數",
    align: "right",
    render: (version) => renderCount(version, version.sample_count),
  },
  {
    id: "quality",
    header: "品質檢查",
    render: (version) =>
      version.quality_status === null ? (
        UNKNOWN
      ) : (
        <StatusBadge {...QUALITY_STATUS_PRESENTATION[version.quality_status]} />
      ),
  },
];

/** 「重新執行」目前的狀態：哪一個版本的請求正在路上、哪一個被後端拒絕。 */
interface RetryState {
  /** 請求還沒有回應的那個版本；沒有請求在路上時為 null。 */
  pendingVersionId: string | null;
  /** 最近一次被拒絕的版本與後端回報的錯誤。 */
  failure: { versionId: string; error: ApiError } | null;
  retry: (versionId: string) => void;
}

/** 把 mutation 的狀態整理成畫面需要的樣子。 */
function useRetryState(): RetryState {
  const { mutate, variables, isPending, error } = useRetryDatasetBuild();
  const hasFailed = error !== null && variables !== undefined;

  return {
    pendingVersionId: isPending && variables !== undefined ? variables : null,
    failure: hasFailed ? { versionId: variables, error: toApiError(error) } : null,
    retry: mutate,
  };
}

type RetryButtonProps = {
  version: DatasetVersion;
  retryState: RetryState;
};

/** 還沒建好的版本可以再執行一次。有請求在路上時不能再按。 */
function RetryButton({ version, retryState }: RetryButtonProps) {
  const { pendingVersionId, retry } = retryState;
  const labels = describeRetryAction(version);

  return (
    <Button disabled={pendingVersionId !== null} onClick={() => retry(version.id)} variant="text">
      {pendingVersionId === version.id ? labels.busy : labels.idle}
    </Button>
  );
}

/** 最後一欄：還沒建好的版本有重新執行，每一列都可以選來看明細。 */
function buildActionColumn(
  selectedId: string | null,
  onSelect: (versionId: string) => void,
  retryState: RetryState,
): DataTableColumn<DatasetVersion> {
  return {
    id: "actions",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (version) => {
      const isSelected = version.id === selectedId;
      return (
        <span className="inline-flex items-center gap-4">
          {canRetryDataset(version) && <RetryButton retryState={retryState} version={version} />}
          <button
            aria-pressed={isSelected}
            className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink aria-pressed:decoration-accent"
            onClick={() => onSelect(version.id)}
            type="button"
          >
            {isSelected ? "檢視中" : "檢視"}
          </button>
        </span>
      );
    },
  };
}

/** 主列下方的補充內容：建置失敗的原因，以及重新執行被拒絕的原因。都沒有就不佔一列。 */
function renderVersionExtras(version: DatasetVersion, retryError: ApiError | null): ReactNode {
  if (version.error_message === null && retryError === null) {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      {version.error_message !== null && (
        <p className="rounded-chip bg-negative-bg px-3 py-2 text-small break-words text-negative">
          {version.error_message}
        </p>
      )}
      {retryError !== null && <SubmitError error={retryError} title="重新執行失敗" />}
    </div>
  );
}

type PollingStatusProps = {
  versionCount: number;
  isPolling: boolean;
};

/** 標題列右側：有版本在建置時說明正在自動更新，否則顯示清單裡有幾個版本。 */
function PollingStatus({ versionCount, isPolling }: PollingStatusProps) {
  if (isPolling) {
    return <StatusBadge label="自動更新中" tone="warning" />;
  }
  if (versionCount === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(versionCount)}</span> 個版本
    </p>
  );
}

type DatasetVersionsPanelProps = {
  view: ResourceView<readonly DatasetVersion[]>;
  /** 清單裡有等待中或建置中的版本，而且輪詢正常運作。 */
  isPolling: boolean;
  /** 正在看明細的版本；沒有選的時候為 null。 */
  selectedId: string | null;
  onSelect: (versionId: string) => void;
  onRetry: () => void;
  className?: string;
};

/**
 * 資料集版本清單：名稱、版本、狀態、標的、範圍、Setup 定義、筆數與品質檢查的結果；
 * 下方是建置失敗的原因。還沒建好的版本可以重新執行；後端拒絕時，原因顯示在那一列的下方。
 */
export function DatasetVersionsPanel({
  view,
  isPolling,
  selectedId,
  onSelect,
  onRetry,
  className,
}: DatasetVersionsPanelProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);
  const retryState = useRetryState();

  const columns = [...VERSION_COLUMNS, buildActionColumn(selectedId, onSelect, retryState)];
  const retryErrorOf = (version: DatasetVersion) =>
    retryState.failure?.versionId === version.id ? retryState.failure.error : null;

  return (
    <ResourceCard
      aside={(versions) => <PollingStatus isPolling={isPolling} versionCount={versions.length} />}
      className={className}
      errorTitle="無法取得資料集版本"
      onRetry={onRetry}
      title="資料集版本 Versions"
      view={view}
    >
      {(versions) => (
        <>
          <DataTable
            columns={columns}
            emptyMessage="還沒有任何資料集。用「建立資料集」表單建立第一個。"
            getRowKey={(version) => version.id}
            label="資料集版本"
            minWidthClass="min-w-260"
            renderDetail={(version) => renderVersionExtras(version, retryErrorOf(version))}
            rows={
              versions === null ? null : limitRows(versions, VISIBLE_VERSION_LIMIT, isShowingAll)
            }
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {versions !== null && (
            <RowLimitToggle
              isShowingAll={isShowingAll}
              limit={VISIBLE_VERSION_LIMIT}
              onToggle={() => setIsShowingAll((current) => !current)}
              total={versions.length}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
