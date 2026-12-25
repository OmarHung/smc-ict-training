import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { formatDecimal, formatUtcDateTime } from "@/lib/format";
import { symbolKey } from "@/lib/marketSymbols";
import type { ResourceView } from "@/lib/resourceView";
import type { MarketSymbol } from "@/types/market";

/** 合約規格還沒有從交易所同步時顯示的文字；不可以用 0 或預設值代替。 */
export const NOT_SYNCED_LABEL = "尚未同步";

const SKELETON_ROW_COUNT = 2;

type SpecValueProps = {
  value: number | null;
  /** 接在數值後面的單位，例如幣別或槓桿的 `x`。 */
  unit?: string | null;
};

function SpecValue({ value, unit }: SpecValueProps) {
  if (value === null) {
    return <span className="whitespace-nowrap text-muted">{NOT_SYNCED_LABEL}</span>;
  }
  return (
    <span className="figure whitespace-nowrap text-ink">
      {formatDecimal(value)}
      {unit != null && <span className="text-muted"> {unit}</span>}
    </span>
  );
}

const COLUMNS: readonly DataTableColumn<MarketSymbol>[] = [
  {
    id: "symbol",
    header: "標的",
    render: (symbol) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{symbol.symbol}</span>
        <span className="figure block text-small text-muted">
          {symbol.exchange} · {symbol.market_type}
          {!symbol.is_active && " · 已停用"}
        </span>
      </>
    ),
  },
  {
    id: "contract_value",
    header: "合約面值",
    align: "right",
    render: (symbol) => (
      <SpecValue unit={symbol.contract_value_currency} value={symbol.contract_value} />
    ),
  },
  {
    id: "tick_size",
    header: "Tick Size",
    align: "right",
    render: (symbol) => <SpecValue value={symbol.tick_size} />,
  },
  {
    id: "lot_size",
    header: "Lot Size",
    align: "right",
    render: (symbol) => <SpecValue value={symbol.lot_size} />,
  },
  {
    id: "min_order_size",
    header: "最小下單量",
    align: "right",
    render: (symbol) => <SpecValue value={symbol.min_order_size} />,
  },
  {
    id: "max_leverage",
    header: "最大槓桿",
    align: "right",
    render: (symbol) => <SpecValue unit="x" value={symbol.max_leverage} />,
  },
  {
    id: "spec_synced_at",
    header: "規格同步時間",
    align: "right",
    render: (symbol) =>
      symbol.spec_synced_at === null ? (
        <span className="whitespace-nowrap text-muted">{NOT_SYNCED_LABEL}</span>
      ) : (
        <span className="figure whitespace-nowrap text-secondary">
          {formatUtcDateTime(symbol.spec_synced_at)}
        </span>
      ),
  },
];

type SymbolsPanelProps = {
  view: ResourceView<readonly MarketSymbol[]>;
  onRetry: () => void;
  className?: string;
};

/** 標的與合約規格。規格來自交易所，還沒同步的欄位如實顯示「尚未同步」。 */
export function SymbolsPanel({ view, onRetry, className }: SymbolsPanelProps) {
  return (
    <ResourceCard
      className={className}
      errorTitle="無法取得標的與合約規格"
      onRetry={onRetry}
      title="標的與合約規格 Instruments"
      view={view}
    >
      {(symbols) => (
        <DataTable
          columns={COLUMNS}
          emptyMessage="後端沒有任何標的。"
          getRowKey={symbolKey}
          label="標的與合約規格"
          minWidthClass="min-w-200"
          rows={symbols}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
    </ResourceCard>
  );
}
