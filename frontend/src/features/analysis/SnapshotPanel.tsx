"use client";

import { useState } from "react";

import { Card } from "@/components/Card";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ErrorState } from "@/components/ErrorState";
import { Skeleton } from "@/components/Skeleton";
import { StaleNotice } from "@/components/StaleNotice";
import { StatusBadge } from "@/components/StatusBadge";
import { SymbolSelect } from "@/components/SymbolSelect";
import { useAnalysisSnapshot } from "@/hooks/useAnalysisSnapshot";
import { EMPTY_VALUE, formatUtcMinute } from "@/lib/format";
import { resolveSymbol, symbolKey } from "@/lib/marketSymbols";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import { isNotFoundError, type ApiError } from "@/services/apiError";
import type { Snapshot } from "@/types/analysis";
import type { MarketSymbol } from "@/types/market";

import {
  describeSnapshot,
  findBiasTimeframe,
  listSnapshotRows,
  presentDirection,
  type SnapshotRow,
} from "./snapshot";
import { renderAsOf, SUMMARY_FIELDS } from "./summaryFields";

const SKELETON_ROW_COUNT = 4;

/** 每個時間框架一列：先是時間框架與它自己的 as_of，接著是摘要的各個欄位。 */
const COLUMNS: readonly DataTableColumn<SnapshotRow>[] = [
  {
    id: "timeframe",
    header: "時間框架",
    render: (row) => <span className="figure text-ink">{row.timeframe}</span>,
  },
  {
    id: "as_of",
    header: "as_of（各自的時間點）",
    render: (row) => renderAsOf(row.summary.as_of),
  },
  ...SUMMARY_FIELDS.map((field) => ({
    id: field.id,
    header: field.header,
    render: (row: SnapshotRow) => field.render(row.summary),
  })),
];

/** 整體偏向，以及它是由哪個時間框架決定、整份快照最新到什麼時候。 */
function BiasSummary({ snapshot }: { snapshot: Snapshot }) {
  const bias = presentDirection(snapshot.market_bias);
  const biasTimeframe = findBiasTimeframe(snapshot);

  return (
    <dl className="flex flex-wrap items-start gap-x-8 gap-y-3">
      <div className="flex flex-col">
        <dt className="mb-2 text-small text-muted">整體偏向 market_bias</dt>
        <dd className="flex h-control items-center gap-2">
          {bias === null ? <span className="text-muted">{EMPTY_VALUE}</span> : <StatusBadge {...bias} />}
          {biasTimeframe !== null && (
            <span className="text-small text-muted">{`以 ${biasTimeframe} 為準`}</span>
          )}
        </dd>
      </div>
      <div className="flex flex-col">
        <dt className="mb-2 text-small text-muted">最新的 as_of</dt>
        <dd className="figure flex h-control items-center text-ink">
          {snapshot.timestamp === null ? EMPTY_VALUE : formatUtcMinute(snapshot.timestamp)}
        </dd>
      </div>
    </dl>
  );
}

type NoAnalysisProps = {
  symbol: MarketSymbol;
  error: ApiError;
};

/** 這個標的還沒有任何完成的分析（後端回 404）：照實說明，不畫任何表格。 */
function NoAnalysis({ symbol, error }: NoAnalysisProps) {
  return (
    <div className="flex flex-col items-start gap-1 px-card pb-card">
      <p className="font-medium text-ink">{`${symbol.symbol} 還沒有完成的分析`}</p>
      <p className="text-secondary">{error.message}</p>
      <p className="text-small text-muted">
        用「建立分析」的表單建立之後，這裡會顯示各時間框架的狀態。
      </p>
    </div>
  );
}

type SnapshotBodyProps = {
  view: ResourceView<Snapshot>;
  symbol: MarketSymbol;
  onRetry: () => void;
};

/** 快照的內容：載入中、還沒有分析、取得失敗、有資料四種情況。 */
function SnapshotBody({ view, symbol, onRetry }: SnapshotBodyProps) {
  if (view.kind === "error") {
    return isNotFoundError(view.error) ? (
      <NoAnalysis error={view.error} symbol={symbol} />
    ) : (
      <ErrorState
        error={view.error}
        lastSuccessAt={view.lastSuccessAt}
        onRetry={onRetry}
        title="無法取得多時間框架快照"
      />
    );
  }
  const snapshot = view.kind === "ready" ? view.data : null;

  return (
    <>
      <DataTable
        columns={COLUMNS}
        emptyMessage="快照裡沒有任何時間框架。"
        getRowKey={(row) => row.timeframe}
        label="多時間框架快照"
        minWidthClass="min-w-280"
        rows={snapshot === null ? null : listSnapshotRows(snapshot)}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
      {snapshot !== null && (
        <p className="px-card pb-card text-small text-muted">{describeSnapshot(snapshot)}</p>
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </>
  );
}

type SymbolSnapshotProps = {
  symbols: readonly MarketSymbol[];
  symbol: MarketSymbol;
  view: ResourceView<Snapshot>;
  onSymbolChange: (key: string) => void;
  onRetry: () => void;
};

/** 標的選單、整體偏向，以及那個標的的快照。 */
function SymbolSnapshot({ symbols, symbol, view, onSymbolChange, onRetry }: SymbolSnapshotProps) {
  return (
    <>
      <div className="flex flex-wrap items-start gap-x-8 gap-y-4 px-card pb-4">
        <SymbolSelect onChange={onSymbolChange} selectedKey={symbolKey(symbol)} symbols={symbols} />
        {view.kind === "ready" && <BiasSummary snapshot={view.data} />}
      </div>
      <SnapshotBody onRetry={onRetry} symbol={symbol} view={view} />
    </>
  );
}

type SnapshotPanelProps = {
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  onRetrySymbols: () => void;
  className?: string;
};

/**
 * 多時間框架快照（`GET /analysis/snapshot`）：每個時間框架取最新一次完成的分析，
 * 各自有自己的 `as_of`，所以每一列都標出它的時間點。
 */
export function SnapshotPanel({ symbolsView, onRetrySymbols, className }: SnapshotPanelProps) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const symbols = symbolsView.kind === "ready" ? symbolsView.data : null;
  const symbol = symbols === null ? null : resolveSymbol(symbols, selectedKey);
  const query = useAnalysisSnapshot(
    symbol === null ? null : { exchange: symbol.exchange, symbol: symbol.symbol },
  );
  const view = toResourceView(query, "keep");
  const isLoading = symbolsView.kind === "loading" || (symbol !== null && view.kind === "loading");

  return (
    <Card className={className} isBusy={isLoading} title="多時間框架快照 Snapshot">
      {symbolsView.kind === "error" && (
        <ErrorState
          error={symbolsView.error}
          lastSuccessAt={symbolsView.lastSuccessAt}
          onRetry={onRetrySymbols}
          title="無法取得標的清單"
        />
      )}
      {symbolsView.kind === "loading" && (
        <div aria-hidden="true" className="px-card pb-card">
          <Skeleton className="h-control w-44" />
        </div>
      )}
      {symbols !== null && symbol === null && (
        <p className="px-card pb-card text-muted">後端沒有任何標的，還沒有可以分析的對象。</p>
      )}
      {symbols !== null && symbol !== null && (
        <SymbolSnapshot
          onRetry={() => void query.refetch()}
          onSymbolChange={setSelectedKey}
          symbol={symbol}
          symbols={symbols}
          view={view}
        />
      )}
    </Card>
  );
}
