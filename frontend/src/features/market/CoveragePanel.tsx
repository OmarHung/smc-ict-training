import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { formatCount, formatUtcMinute } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { Coverage } from "@/types/market";

import { countCandles, sortCoverage } from "./coverage";

/** 載入中顯示的列數。 */
const SKELETON_ROW_COUNT = 5;

const COLUMNS: readonly DataTableColumn<Coverage>[] = [
  {
    id: "symbol",
    header: "標的",
    render: (row) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{row.symbol}</span>
        <span className="figure block text-small text-muted">{row.exchange}</span>
      </>
    ),
  },
  {
    id: "timeframe",
    header: "時間框架",
    render: (row) => <span className="figure text-ink">{row.timeframe}</span>,
  },
  {
    id: "first",
    header: "第一根 K 線",
    render: (row) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcMinute(row.first_open_time)}
      </span>
    ),
  },
  {
    id: "last",
    header: "最後一根 K 線",
    render: (row) => (
      <span className="figure whitespace-nowrap text-secondary">
        {formatUtcMinute(row.last_open_time)}
      </span>
    ),
  },
  {
    id: "total",
    header: "總筆數",
    align: "right",
    render: (row) => <span className="figure text-ink">{formatCount(row.total_rows)}</span>,
  },
  {
    id: "closed",
    header: "已收盤",
    align: "right",
    render: (row) => <span className="figure text-secondary">{formatCount(row.closed_rows)}</span>,
  },
];

function getRowKey(row: Coverage): string {
  return `${row.exchange}:${row.symbol}:${row.timeframe}`;
}

type CoveragePanelProps = {
  view: ResourceView<readonly Coverage[]>;
  onRetry: () => void;
  className?: string;
};

/** 覆蓋範圍：每個「標的 × 時間框架」從哪一根到哪一根、總共幾根、其中幾根已收盤。 */
export function CoveragePanel({ view, onRetry, className }: CoveragePanelProps) {
  return (
    <ResourceCard
      aside={(coverage) =>
        coverage.length > 0 && (
          <p className="text-small whitespace-nowrap text-muted">
            共 <span className="figure text-ink">{formatCount(countCandles(coverage))}</span> 根
          </p>
        )
      }
      className={className}
      errorTitle="無法取得資料覆蓋範圍"
      onRetry={onRetry}
      title="覆蓋範圍 Coverage"
      view={view}
    >
      {(coverage) => (
        <DataTable
          columns={COLUMNS}
          emptyMessage="資料庫裡還沒有任何 K 線。建立同步工作之後，這裡會列出已收集的範圍。"
          getRowKey={getRowKey}
          label="覆蓋範圍"
          minWidthClass="min-w-160"
          rows={coverage === null ? null : sortCoverage(coverage)}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
    </ResourceCard>
  );
}
