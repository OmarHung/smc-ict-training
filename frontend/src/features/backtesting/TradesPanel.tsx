"use client";

import { useState } from "react";

import { Card } from "@/components/Card";
import { DataTable } from "@/components/DataTable";
import { ErrorState } from "@/components/ErrorState";
import { Pagination } from "@/components/Pagination";
import { StaleNotice } from "@/components/StaleNotice";
import { useBacktestTrades } from "@/hooks/useBacktests";
import { toggleMember } from "@/lib/collections";
import { toResourceView } from "@/lib/resourceView";
import type { BacktestDetail, BacktestResult, BacktestTrade } from "@/types/backtest";

import { isPerformanceOverstated } from "./backtests";
import { CostNotice, InSampleMark } from "./HonestyNotices";
import { buildTradeColumns, buildTradeDetailColumn, tradeDetailId } from "./tradeColumns";
import { TradeDetail } from "./TradeDetail";
import { TradeFilters } from "./TradeFilters";
import {
  buildTradeQuery,
  EMPTY_TRADE_FILTERS,
  hasActiveTradeFilters,
  TRADE_PAGE_SIZE,
  type TradeFilterValues,
} from "./tradeQuery";

const SKELETON_ROW_COUNT = 5;

const NET_NOTE =
  "「淨損益」與「淨 R」已經扣掉這筆交易的手續費、滑價與點差、資金費率；展開一列可以看未扣成本的數字、每一次成交，以及進場當下的 Setup。交易依出場的先後排列。";

/** 這個回測使用的 Setup 定義（名稱）；設定裡沒有名稱的不列入。 */
function listDefinitionNames(job: BacktestDetail): string[] {
  return (job.spec.definitions ?? [])
    .map((definition) => definition.name)
    .filter((name): name is string => name !== null);
}

/** 篩選條件、目前的頁數與展開的列。換篩選條件時回到第一頁，展開的列也收起來。 */
function useTradeTable() {
  const [filters, setFilters] = useState<TradeFilterValues>(EMPTY_TRADE_FILTERS);
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set());

  const changeFilters = (patch: Partial<TradeFilterValues>) => {
    setFilters((current) => ({ ...current, ...patch }));
    setOffset(0);
    setExpanded(new Set());
  };
  const toggleRow = (sequence: number) => setExpanded((current) => toggleMember(current, sequence));

  return { filters, offset, expanded, changeFilters, setOffset, toggleRow };
}

type TradeTableState = ReturnType<typeof useTradeTable>;

type TradeRowsProps = TradesPanelProps & {
  table: TradeTableState;
  /** 這一頁的交易；還在載入時為 null。 */
  rows: readonly BacktestTrade[] | null;
};

/** 交易的表格；展開的列下方是那一筆的明細。 */
function TradeRows({ job, result, table, rows }: TradeRowsProps) {
  const columns = [
    ...buildTradeColumns({ trades: rows, isOverstated: isPerformanceOverstated(result) }),
    buildTradeDetailColumn(table.expanded, table.toggleRow),
  ];
  const renderDetail = (trade: BacktestTrade) =>
    table.expanded.has(trade.sequence) ? (
      <TradeDetail id={tradeDetailId(trade)} jobId={job.id} trade={trade} variant={result.variant} />
    ) : null;

  return (
    <DataTable
      columns={columns}
      emptyMessage={
        hasActiveTradeFilters(table.filters)
          ? "沒有符合篩選條件的交易。"
          : "這個策略沒有任何交易。"
      }
      getRowKey={(trade) => String(trade.sequence)}
      label="交易明細"
      minWidthClass="min-w-300"
      renderDetail={renderDetail}
      rows={rows}
      skeletonRowCount={SKELETON_ROW_COUNT}
    />
  );
}

/** 表格上方一律看得到的說明：扣了哪些成本，以及這個策略的績效是不是高估的。 */
function TradeNotes({ result }: Pick<TradesPanelProps, "result">) {
  return (
    <div className="flex flex-col items-start gap-2 px-card pb-4">
      <CostNotice costsIncluded={result.costs_included} />
      <InSampleMark result={result} />
      <p className="text-small text-muted">{NET_NOTE}</p>
    </div>
  );
}

function TradesPanelBody({ job, result }: TradesPanelProps) {
  const table = useTradeTable();
  const query = useBacktestTrades(
    job.id,
    buildTradeQuery(result.variant, table.filters, table.offset),
  );
  const view = toResourceView(query, "keep");
  const page = view.kind === "ready" ? view.data : null;

  return (
    <Card isBusy={view.kind === "loading" || query.isPlaceholderData} title="交易明細 Trades">
      <TradeNotes result={result} />
      <TradeFilters
        definitions={listDefinitionNames(job)}
        filters={table.filters}
        onChange={table.changeFilters}
        symbols={job.symbols}
      />
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得交易明細"
        />
      ) : (
        <TradeRows
          job={job}
          result={result}
          rows={page === null ? null : page.data}
          table={table}
        />
      )}
      {page !== null && (
        <Pagination
          isUpdating={query.isPlaceholderData}
          meta={page.meta}
          onChange={table.setOffset}
          pageSize={TRADE_PAGE_SIZE}
          rowCount={page.data.length}
        />
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}

type TradesPanelProps = {
  /** 這個回測（篩選條件的選項來自它的標的與 Setup 定義）。 */
  job: BacktestDetail;
  /** 要看的那個策略。 */
  result: BacktestResult;
};

/**
 * 一個策略的交易（`GET /backtests/{id}/trades`）：篩選與分頁都由後端處理。
 * 展開一列可以看成本拆解、每一次成交，以及進場當下的 Setup 與模型分數。
 * 換策略時整個重來：篩選條件、頁數與展開的列都不帶到另一個策略。
 */
export function TradesPanel({ job, result }: TradesPanelProps) {
  return <TradesPanelBody job={job} key={result.variant} result={result} />;
}
