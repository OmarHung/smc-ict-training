import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";
import { formatCount, formatDecimal, formatUtcMinute } from "@/lib/format";
import { describeDirection } from "@/lib/setupLabels";
import type { BacktestTrade } from "@/types/backtest";

import { formatMoney, formatOptionalR, formatScore, formatSignedMoney } from "./backtestFormat";
import { describeExitReason } from "./backtestLabels";
import { tradeCost } from "./tradeFacts";

/** 展開的明細在頁面上的 id，給展開按鈕的 `aria-controls` 用。 */
export function tradeDetailId(trade: Pick<BacktestTrade, "sequence">): string {
  return `backtest-trade-${trade.sequence}`;
}

function figure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

function label(text: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{text}</span>;
}

function time(value: string): ReactNode {
  return <span className="figure whitespace-nowrap text-secondary">{formatUtcMinute(value)}</span>;
}

function figureColumn(
  id: string,
  header: string,
  format: (trade: BacktestTrade) => string,
): DataTableColumn<BacktestTrade> {
  return { id, header, align: "right", render: (trade) => figure(format(trade)) };
}

/**
 * 一筆交易的淨損益用什麼顏色。單筆的損益是已經發生的事實，平常依正負用綠與紅；
 * 但策略包含樣本內的交易（或不知道有沒有）時一律用中性色：一整排綠色會讓高估的績效看起來像成果。
 */
function profitClass(netPnl: number, isOverstated: boolean): string {
  if (isOverstated || netPnl === 0) {
    return "text-ink";
  }
  return netPnl > 0 ? "text-positive-ink" : "text-negative";
}

/** 這一頁的交易帶了哪些模型的分數（依出現的先後）；純規則策略沒有。 */
export function listScoreNames(trades: readonly BacktestTrade[]): string[] {
  return [...new Set(trades.flatMap((trade) => Object.keys(trade.scores)))];
}

/** 這筆交易是什麼、什麼時候進出場。 */
const IDENTITY_COLUMNS: readonly DataTableColumn<BacktestTrade>[] = [
  figureColumn("sequence", "#", (trade) => formatCount(trade.sequence)),
  { id: "exit_time", header: "出場時間", render: (trade) => time(trade.exit_time) },
  { id: "entry_time", header: "進場時間", render: (trade) => time(trade.entry_time) },
  {
    id: "symbol",
    header: "標的",
    render: (trade) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{trade.symbol}</span>
        <span className="figure block text-small text-muted">{trade.timeframe}</span>
      </>
    ),
  },
  {
    id: "definition",
    header: "定義",
    render: (trade) => (
      <span className="figure whitespace-nowrap text-secondary">{trade.definition}</span>
    ),
  },
  {
    id: "direction",
    header: "方向",
    render: (trade) => label(describeDirection(trade.direction)),
  },
  figureColumn("entry_price", "進場價", (trade) => formatDecimal(trade.entry_price)),
  figureColumn("exit_price", "出場價", (trade) => formatDecimal(trade.exit_price)),
];

/** 結果：已扣成本的損益與 R、這筆付出的成本，以及怎麼出場的。 */
function buildResultColumns(
  isOverstated: boolean,
  describeExit: (code: string) => string,
): DataTableColumn<BacktestTrade>[] {
  return [
    {
      id: "net_pnl",
      header: "淨損益",
      align: "right",
      render: (trade) => (
        <span
          className={`figure whitespace-nowrap ${profitClass(trade.net_pnl, isOverstated)}`}
        >
          {formatSignedMoney(trade.net_pnl)}
        </span>
      ),
    },
    figureColumn("r_net", "淨 R", (trade) => formatOptionalR(trade.r_net)),
    figureColumn("cost", "成本", (trade) => formatMoney(tradeCost(trade))),
    {
      id: "exit_reason",
      header: "出場原因",
      render: (trade) => label(describeExit(trade.exit_reason)),
    },
  ];
}

/** 每個模型一欄：進場當下的分數。這筆交易沒有那個模型的分數時是破折號。 */
function buildScoreColumns(names: readonly string[]): DataTableColumn<BacktestTrade>[] {
  return names.map((name) =>
    figureColumn(`score:${name}`, `分數：${name}`, (trade) => formatScore(trade.scores[name])),
  );
}

type TradeColumnOptions = {
  /** 這一頁的交易；還在載入時為 null（此時不知道有哪些模型分數）。 */
  trades: readonly BacktestTrade[] | null;
  /** 這個策略包含樣本內的交易：損益不用獲利的顏色。 */
  isOverstated: boolean;
  /** 出場原因怎麼稱呼；沒有給時用回測的名稱。 */
  describeExit?: (code: string) => string;
};

/** 交易表格的欄位。模型分數的欄位只有這一頁的交易帶有分數時才出現。 */
export function buildTradeColumns({
  trades,
  isOverstated,
  describeExit = describeExitReason,
}: TradeColumnOptions): DataTableColumn<BacktestTrade>[] {
  return [
    ...IDENTITY_COLUMNS,
    ...buildResultColumns(isOverstated, describeExit),
    ...buildScoreColumns(listScoreNames(trades ?? [])),
  ];
}

/** 展開 / 收合按鈕給輔助科技的名稱：帶上是第幾筆交易，各列的按鈕才分得出來。 */
function describeToggle(isExpanded: boolean, sequence: number): string {
  return `${isExpanded ? "收合" : "展開"}第 ${formatCount(sequence)} 筆交易`;
}

/** 最後一欄：展開 / 收合這筆交易的明細。看得到的文字只有「展開 / 收合」。 */
export function buildTradeDetailColumn(
  expanded: ReadonlySet<number>,
  onToggle: (sequence: number) => void,
): DataTableColumn<BacktestTrade> {
  return {
    id: "detail",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (trade) => {
      const isExpanded = expanded.has(trade.sequence);
      return (
        <button
          aria-controls={isExpanded ? tradeDetailId(trade) : undefined}
          aria-expanded={isExpanded}
          aria-label={describeToggle(isExpanded, trade.sequence)}
          className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
          onClick={() => onToggle(trade.sequence)}
          type="button"
        >
          {isExpanded ? "收合" : "展開"}
        </button>
      );
    },
  };
}
