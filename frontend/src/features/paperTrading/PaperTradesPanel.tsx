"use client";

import { useState } from "react";

import { DataTable } from "@/components/DataTable";
import { CostNotice } from "@/features/backtesting/HonestyNotices";
import {
  buildTradeColumns,
  buildTradeDetailColumn,
  tradeDetailId,
} from "@/features/backtesting/tradeColumns";
import { usePaperTrades, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { toggleMember } from "@/lib/collections";
import type { PaperTrade } from "@/types/paperTrading";

import { LEDGER_PAGE_SIZE, PagedLedgerCard } from "./PagedLedgerCard";
import { describePaperExitReason } from "./paperLabels";
import { PaperTradeDetail } from "./PaperTradeDetail";

const SKELETON_ROW_COUNT = 5;

const NET_NOTE =
  "「淨損益」與「淨 R」已經扣掉這筆交易的手續費、滑價與點差、資金費率；展開一列可以看未扣成本的數字、每一次成交，以及進場當下的 Setup 與每一項檢查。最新出場的交易排在最前面。";

type PaperTradesPanelProps = {
  sessionId: string;
  pollInterval: PaperPollInterval;
};

/**
 * 已經出場的交易（`GET /paper-trading/trades`），分頁與排序由後端處理：最新出場的在最前面，這裡不重新排序。
 * 展開一列可以看成本拆解、每一次成交，以及進場當下的 Setup、決策與風險限制的每一項檢查。
 * 所有交易都是模擬的成交。
 */
export function PaperTradesPanel({ sessionId, pollInterval }: PaperTradesPanelProps) {
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set());
  const query = usePaperTrades(sessionId, { limit: LEDGER_PAGE_SIZE, offset }, pollInterval);
  const toggleRow = (sequence: number) => setExpanded((current) => toggleMember(current, sequence));

  return (
    <PagedLedgerCard
      errorTitle="無法取得已出場的交易"
      header={
        <div className="flex flex-col items-start gap-2 px-card pb-4">
          <CostNotice costsIncluded />
          <p className="text-small text-muted">{NET_NOTE}</p>
        </div>
      }
      offset={offset}
      onPageChange={setOffset}
      query={query}
      title="已出場的交易 Closed Positions"
    >
      {(trades: readonly PaperTrade[] | null) => (
        <DataTable
          columns={[
            ...buildTradeColumns({
              trades,
              isOverstated: false,
              describeExit: describePaperExitReason,
            }),
            buildTradeDetailColumn(expanded, toggleRow),
          ]}
          emptyMessage="這個帳戶還沒有任何已經出場的交易。"
          getRowKey={(trade) => String(trade.sequence)}
          label="已出場的交易"
          minWidthClass="min-w-300"
          renderDetail={(trade) =>
            expanded.has(trade.sequence) ? (
              <PaperTradeDetail id={tradeDetailId(trade)} sessionId={sessionId} trade={trade} />
            ) : null
          }
          rows={trades}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
    </PagedLedgerCard>
  );
}
