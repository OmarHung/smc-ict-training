import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";
import { formatCount } from "@/lib/format";
import type { BacktestResultSummary } from "@/types/backtest";

import { formatOptionalR, formatPercent, formatRate, formatRatio } from "./backtestFormat";
import {
  InSampleMark,
  NetProfitFigure,
  NoTradesMark,
  ReturnFigure,
  SmallSampleMark,
  StrategyVerdict,
} from "./HonestyNotices";

/**
 * 一個策略最重要的幾個數字，清單與明細的策略比較共用同一組欄位。
 * 數字都已扣除交易成本（表格旁邊由 `CostNotice` 說明）；沒有值的顯示破折號。
 */

function figure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

/** 策略的名稱；包含樣本內的交易、交易太少、或沒有任何交易時，標記緊跟在名稱下面。 */
function renderStrategy(result: BacktestResultSummary): ReactNode {
  return (
    <span className="flex flex-col items-start gap-1">
      <span className="text-ink">{result.label}</span>
      <InSampleMark result={result} />
      <SmallSampleMark result={result} />
      <NoTradesMark result={result} />
    </span>
  );
}

export const STRATEGY_COLUMNS: readonly DataTableColumn<BacktestResultSummary>[] = [
  { id: "strategy", header: "策略", render: renderStrategy },
  {
    id: "trade_count",
    header: "交易筆數",
    align: "right",
    render: (result) => figure(formatCount(result.trade_count)),
  },
  {
    id: "net_profit",
    header: "淨損益",
    align: "right",
    render: (result) => <NetProfitFigure result={result} />,
  },
  {
    id: "total_return_pct",
    header: "報酬率",
    align: "right",
    render: (result) => <ReturnFigure result={result} />,
  },
  {
    id: "max_drawdown_pct",
    header: "最大回撤",
    align: "right",
    render: (result) => figure(formatPercent(result.max_drawdown_pct)),
  },
  {
    id: "win_rate",
    header: "勝率",
    align: "right",
    render: (result) => figure(formatRate(result.win_rate)),
  },
  {
    id: "profit_factor",
    header: "獲利因子",
    align: "right",
    render: (result) => figure(formatRatio(result.profit_factor)),
  },
  {
    id: "average_r",
    header: "平均 R",
    align: "right",
    render: (result) => figure(formatOptionalR(result.average_r)),
  },
  {
    id: "sharpe",
    header: "Sharpe",
    align: "right",
    render: (result) => figure(formatRatio(result.sharpe)),
  },
  {
    id: "verdict",
    header: "結論（只看樣本外）",
    render: (result) => <StrategyVerdict result={result} />,
  },
];
