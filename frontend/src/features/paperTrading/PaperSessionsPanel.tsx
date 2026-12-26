"use client";

import { useState, type ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { limitRows, RowLimitToggle } from "@/components/RowLimitToggle";
import { StatusBadge } from "@/components/StatusBadge";
import { formatMoney, formatSignedPercent } from "@/features/backtesting/backtestFormat";
import { EMPTY_VALUE, formatCount, formatUtcMinute, shortRunId } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { PAPER_STATUS_PRESENTATION } from "@/lib/status";
import { PAPER_SESSION_LIMIT } from "@/services/paperTradingApi";
import type { PaperSession } from "@/types/paperTrading";

import { describeStopReason } from "./paperLabels";
import { describeAsOf } from "./paperSessions";

/** 預設只列出最近的幾個帳戶，其餘的收在「顯示全部」後面。 */
const VISIBLE_SESSION_LIMIT = 8;
const SKELETON_ROW_COUNT = 3;

/** 狀態，以及停止的原因（已經停止的帳戶才有）。 */
function renderStatus(session: PaperSession): ReactNode {
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusBadge {...PAPER_STATUS_PRESENTATION[session.status]} />
      {session.stop_reason !== null && (
        <span className="text-small whitespace-nowrap text-muted">
          {describeStopReason(session.stop_reason)}
        </span>
      )}
    </span>
  );
}

/**
 * 處理到哪一刻，下面一行是什麼時候開始的。兩個時間放在同一格：
 * 清單旁邊是開始模擬交易的表單，各占一欄的話最後幾欄會被固定在右邊的「檢視」蓋住。
 */
function renderProgress(session: PaperSession): ReactNode {
  return (
    <>
      <span className="figure whitespace-nowrap text-secondary">{describeAsOf(session.as_of)}</span>
      <span className="block text-small whitespace-nowrap text-muted">
        開始於 <span className="figure">{formatUtcMinute(session.started_at)}</span>
      </span>
    </>
  );
}

/** 報酬率；還沒處理過任何一根 K 線時還沒有報酬可言，顯示破折號而不是 0。 */
function describeReturn(session: PaperSession): string {
  return session.as_of === null ? EMPTY_VALUE : formatSignedPercent(session.total_return_pct);
}

const SESSION_COLUMNS: readonly DataTableColumn<PaperSession>[] = [
  {
    id: "name",
    header: "名稱",
    render: (session) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{session.name}</span>
        <span className="figure block text-small text-muted">{shortRunId(session.id)}</span>
      </>
    ),
  },
  { id: "status", header: "狀態", render: renderStatus },
  { id: "as_of", header: "處理到", render: renderProgress },
  {
    id: "equity",
    header: "權益",
    align: "right",
    render: (session) => (
      <span className="figure whitespace-nowrap text-ink">{formatMoney(session.equity)}</span>
    ),
  },
  {
    id: "total_return_pct",
    header: "報酬率",
    align: "right",
    render: (session) => (
      <span className="figure whitespace-nowrap text-ink">{describeReturn(session)}</span>
    ),
  },
];

/** 最後一欄：選擇要看哪一個帳戶；正在看的那一個標示出來。 */
function buildSelectColumn(
  selectedId: string | null,
  onSelect: (sessionId: string) => void,
): DataTableColumn<PaperSession> {
  return {
    id: "select",
    header: "檢視",
    align: "right",
    isPinned: true,
    render: (session) => {
      const isSelected = session.id === selectedId;
      return (
        <button
          aria-label={`檢視 ${session.name}`}
          aria-pressed={isSelected}
          className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink aria-pressed:no-underline"
          onClick={() => onSelect(session.id)}
          type="button"
        >
          {isSelected ? "檢視中" : "檢視"}
        </button>
      );
    },
  };
}

/** 主列下方：後端回報的問題。不能繼續的帳戶用紅色，還在進行、暫時遇到問題的用琥珀色。 */
function renderProblem(session: PaperSession): ReactNode {
  if (session.error_message === null) {
    return null;
  }
  const tone =
    session.status === "failed" ? "bg-negative-bg text-negative" : "bg-warning-bg text-warning";
  return (
    <p className={`rounded-chip px-3 py-2 text-small break-words ${tone}`}>
      {session.error_message}
    </p>
  );
}

type PollingStatusProps = {
  sessionCount: number;
  isPolling: boolean;
};

/** 標題列右側：有帳戶在進行時說明正在自動更新，否則顯示清單裡有幾個帳戶。 */
function PollingStatus({ sessionCount, isPolling }: PollingStatusProps) {
  if (isPolling) {
    return <StatusBadge label="自動更新中" tone="warning" />;
  }
  if (sessionCount === 0) {
    return null;
  }
  return (
    <p className="text-small whitespace-nowrap text-muted">
      最近 <span className="figure text-ink">{formatCount(sessionCount)}</span> 個帳戶
    </p>
  );
}

/**
 * 清單回來的數量到了一次取的上限：更早建立的帳戶可能沒有列出來，要說清楚。
 * 清單沒有分頁，這裡只說明，不提供更多。
 */
function SessionLimitNote({ sessionCount }: { sessionCount: number }) {
  if (sessionCount < PAPER_SESSION_LIMIT) {
    return null;
  }
  return (
    <p className="border-t border-rule px-card py-3 text-small text-muted" role="note">
      只顯示最近建立的 {formatCount(PAPER_SESSION_LIMIT)}{" "}
      個帳戶；更早建立的帳戶不在這份清單裡。
    </p>
  );
}

type PaperSessionsPanelProps = {
  view: ResourceView<readonly PaperSession[]>;
  /** 目前在看的帳戶；清單是空的時候是 null。 */
  selectedId: string | null;
  onSelect: (sessionId: string) => void;
  /** 清單裡有進行中的帳戶，而且輪詢正常運作。 */
  isPolling: boolean;
  onRetry: () => void;
  className?: string;
};

/**
 * 模擬交易帳戶清單：名稱、狀態、處理到哪一刻（與開始的時間）、權益與報酬率（已扣除交易成本）。
 * 點「檢視」選擇要看哪一個帳戶，預設是最近的那一個。權益與報酬率不用獲利或虧損的顏色。
 */
export function PaperSessionsPanel({
  view,
  selectedId,
  onSelect,
  isPolling,
  onRetry,
  className,
}: PaperSessionsPanelProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);

  return (
    <ResourceCard
      aside={(sessions) => <PollingStatus isPolling={isPolling} sessionCount={sessions.length} />}
      className={className}
      errorTitle="無法取得模擬交易帳戶"
      onRetry={onRetry}
      title="模擬交易帳戶 Accounts"
      view={view}
    >
      {(sessions) => (
        <>
          <DataTable
            columns={[...SESSION_COLUMNS, buildSelectColumn(selectedId, onSelect)]}
            emptyMessage="還沒有任何模擬交易帳戶。用「開始模擬交易」表單開始第一個。"
            getRowKey={(session) => session.id}
            label="模擬交易帳戶"
            minWidthClass="min-w-160"
            renderDetail={renderProblem}
            rows={
              sessions === null ? null : limitRows(sessions, VISIBLE_SESSION_LIMIT, isShowingAll)
            }
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {sessions !== null && (
            <RowLimitToggle
              isShowingAll={isShowingAll}
              limit={VISIBLE_SESSION_LIMIT}
              onToggle={() => setIsShowingAll((current) => !current)}
              total={sessions.length}
            />
          )}
          {sessions !== null && <SessionLimitNote sessionCount={sessions.length} />}
        </>
      )}
    </ResourceCard>
  );
}
