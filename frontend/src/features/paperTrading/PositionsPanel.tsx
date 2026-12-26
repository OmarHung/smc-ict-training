"use client";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ResourceCard } from "@/components/ResourceCard";
import { formatMoney, formatSignedMoney } from "@/features/backtesting/backtestFormat";
import { usePaperPositions, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { formatCount, formatDecimal } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { describeDirection } from "@/lib/setupLabels";
import type { PaperPosition } from "@/types/paperTrading";

import { figureCell, figureColumn, labelCell, timeCell } from "./ledgerCells";
import { decimalOrEmpty } from "./paperFormat";

const SKELETON_ROW_COUNT = 2;

/**
 * 表格上方的說明。後端的 `unrealized_pnl` 只是價差（做空反過來），沒有扣手續費與資金費率：
 * 那兩項在成交與結算時已經從餘額扣掉，另外列在同一列的欄位裡。
 * `funding` 是資金費率的淨支出，所以正值是付出、負值是收到。
 */
const POSITION_NOTES: readonly string[] = [
  "標記價是 as_of 那一根 K 線的收盤價，不是即時報價。",
  "未實現損益只算價差（標記價與進場價的差 × 口數 × 合約大小）；這個部位已經付的手續費與資金費率不在裡面，它們已經從餘額扣除，列在同一列的欄位裡。",
  "「資金費率」是淨支出：正值是付出，負值是收到。",
];

/** 兩個值上下排：上面是現在的，下面是一開始的。 */
function currentAndInitial(current: number, initial: number) {
  return (
    <>
      <span className="figure whitespace-nowrap text-ink">{formatDecimal(current)}</span>
      <span className="figure block text-small whitespace-nowrap text-muted">
        一開始 {formatDecimal(initial)}
      </span>
    </>
  );
}

const POSITION_COLUMNS: readonly DataTableColumn<PaperPosition>[] = [
  {
    id: "symbol",
    header: "標的",
    render: (position) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{position.symbol}</span>
        <span className="figure block text-small text-muted">{position.timeframe}</span>
      </>
    ),
  },
  {
    id: "definition",
    header: "定義",
    render: (position) => (
      <span className="figure whitespace-nowrap text-secondary">{position.definition}</span>
    ),
  },
  { id: "direction", header: "方向", render: (position) => labelCell(describeDirection(position.direction)) },
  { id: "entry_time", header: "進場時間", render: (position) => timeCell(position.entry_time) },
  figureColumn("entry_price", "進場價", (position) => formatDecimal(position.entry_price)),
  {
    id: "contracts",
    header: "口數",
    align: "right",
    render: (position) => currentAndInitial(position.contracts, position.initial_contracts),
  },
  {
    id: "stop_loss",
    header: "停損",
    align: "right",
    render: (position) => currentAndInitial(position.stop_loss, position.initial_stop_loss),
  },
  figureColumn("take_profit", "停利", (position) => formatDecimal(position.take_profit)),
  figureColumn("mark_price", "標記價", (position) => decimalOrEmpty(position.mark_price)),
  {
    id: "unrealized_pnl",
    header: "未實現損益",
    align: "right",
    render: (position) => figureCell(formatSignedMoney(position.unrealized_pnl)),
  },
  figureColumn("fees", "手續費", (position) => formatMoney(position.fees)),
  figureColumn("funding", "資金費率", (position) => formatSignedMoney(position.funding)),
  {
    id: "holding_deadline",
    header: "持有期限",
    render: (position) => timeCell(position.holding_deadline),
  },
];

type PositionsPanelProps = {
  sessionId: string;
  pollInterval: PaperPollInterval;
};

/**
 * 還持有的部位（`GET /paper-trading/positions`）。口數與停損同時列出現在的與一開始的：
 * 分批停利之後口數會變少，保本或移動停損之後停損會改變。未實現損益不用獲利或虧損的顏色。
 */
export function PositionsPanel({ sessionId, pollInterval }: PositionsPanelProps) {
  const query = usePaperPositions(sessionId, pollInterval);
  const view = toResourceView(query, "keep");

  return (
    <ResourceCard
      aside={(positions) => (
        <span className="figure text-small text-muted">{formatCount(positions.length)} 個</span>
      )}
      errorTitle="無法取得還持有的部位"
      onRetry={() => void query.refetch()}
      title="還持有的部位 Open Positions"
      view={view}
    >
      {(positions) => (
        <>
          <div className="px-card pb-4">
            <ul
              aria-label="部位表的說明"
              className="flex list-disc flex-col gap-1 pl-5 text-small text-muted"
            >
              {POSITION_NOTES.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </div>
          <DataTable
            columns={POSITION_COLUMNS}
            emptyMessage="目前沒有持有任何部位。"
            getRowKey={(position) => position.setup_id}
            label="還持有的部位"
            minWidthClass="min-w-300"
            rows={positions}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
        </>
      )}
    </ResourceCard>
  );
}
