"use client";

import { useMemo } from "react";

import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { useInvalidateWhenSettled } from "@/hooks/useInvalidateWhenSettled";
import {
  isPaperActive,
  PAPER_QUERY_KEYS,
  usePaperSession,
  type PaperPollInterval,
} from "@/hooks/usePaperTrading";
import { toResourceView } from "@/lib/resourceView";
import type { ApiError } from "@/services/apiError";
import type { PaperSessionDetail } from "@/types/paperTrading";

import { AccountOverview } from "./AccountOverview";
import { OrdersPanel } from "./OrdersPanel";
import { PaperEquityPanel } from "./PaperEquityPanel";
import { PaperPerformanceReport } from "./PaperPerformanceReport";
import { PaperTradesPanel } from "./PaperTradesPanel";
import { PositionsPanel } from "./PositionsPanel";
import { SessionStatusCard } from "./SessionStatusCard";
import { SignalsPanel } from "./SignalsPanel";
import { StrategyCard } from "./StrategyCard";
import { TransactionsPanel } from "./TransactionsPanel";

const STATUS_TITLE = "帳戶狀態 Status";

type AccountSectionsProps = {
  sessionId: string;
  detail: PaperSessionDetail;
  /** 底下各個區塊多久更新一次；帳戶已經結束時是 false（不輪詢）。 */
  pollInterval: PaperPollInterval;
  /** 帳戶的內容是什麼時候從後端取得的（epoch 毫秒）。 */
  fetchedAt: number;
  /** 重新整理失敗、畫面上是先前的內容時的錯誤。 */
  refreshError: ApiError | null;
};

/** 帳戶的每一個區塊，依畫面上的順序。 */
function AccountSections({
  sessionId,
  detail,
  pollInterval,
  fetchedAt,
  refreshError,
}: AccountSectionsProps) {
  return (
    <>
      <SessionStatusCard detail={detail} fetchedAt={fetchedAt} refreshError={refreshError} />
      <AccountOverview detail={detail} />
      <StrategyCard detail={detail} />
      <PositionsPanel pollInterval={pollInterval} sessionId={sessionId} />
      <OrdersPanel pollInterval={pollInterval} sessionId={sessionId} />
      <PaperTradesPanel pollInterval={pollInterval} sessionId={sessionId} />
      <SignalsPanel pollInterval={pollInterval} sessionId={sessionId} />
      <TransactionsPanel pollInterval={pollInterval} sessionId={sessionId} />
      <PaperEquityPanel name={detail.name} pollInterval={pollInterval} sessionId={sessionId} />
      <PaperPerformanceReport pollInterval={pollInterval} sessionId={sessionId} />
    </>
  );
}

type PaperAccountProps = {
  sessionId: string;
  /** 帳戶進行中時多久更新一次（毫秒）。 */
  pollIntervalMs: number;
};

/**
 * 一個模擬交易帳戶的完整內容：狀態、帳戶總覽、使用中的策略與模型、還持有的部位、進場單、
 * 已出場的交易、訊號、交易明細、權益曲線與績效報告。
 *
 * 帳戶進行中時每一塊都自動更新；結束之後不再輪詢，結束的那一刻全部重新取得一次（最後的平倉要看得到）。
 * 帳戶本身取不到時不顯示底下的任何區塊。
 */
export function PaperAccount({ sessionId, pollIntervalMs }: PaperAccountProps) {
  const query = usePaperSession(sessionId, pollIntervalMs);
  const view = toResourceView(query, "keep");
  const isActive = view.kind === "ready" && isPaperActive(view.data);
  // 固定的陣列：帳戶從進行中變成結束時，底下的資料與帳戶清單各重新取得一次。
  const settledKeys = useMemo(
    () => [PAPER_QUERY_KEYS.ledger(sessionId), PAPER_QUERY_KEYS.sessions],
    [sessionId],
  );
  useInvalidateWhenSettled(isActive, settledKeys);

  if (view.kind === "loading") {
    return (
      <Card isBusy title={STATUS_TITLE}>
        <p className="px-card pb-card text-muted" role="status">
          正在讀取這個模擬交易帳戶…
        </p>
      </Card>
    );
  }
  if (view.kind === "error") {
    return (
      <Card title={STATUS_TITLE}>
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這個模擬交易帳戶"
        />
      </Card>
    );
  }
  return (
    <AccountSections
      detail={view.data}
      fetchedAt={query.dataUpdatedAt}
      pollInterval={isActive ? pollIntervalMs : false}
      refreshError={view.refreshError}
      sessionId={sessionId}
    />
  );
}
