import { describeDirection } from "@/lib/setupLabels";
import type { BacktestMetrics, MonthlyReturn, TradeStats } from "@/types/backtest";

/**
 * 把績效報告整理成表格的一列一列。報告裡缺少的部分不產生列（或是整列沒有值），
 * 由畫面說明沒有資料；這裡不補任何數字。
 */

/** 多 / 空其中一邊的統計；報告沒有那一邊時 `stats` 是 null，整列顯示破折號。 */
export interface DirectionRow {
  /** 後端的方向代碼（`long` / `short`）。 */
  key: string;
  label: string;
  stats: TradeStats | null;
}

/** 做多與做空各自的統計，固定兩列、做多在前。 */
export function listDirectionRows(metrics: BacktestMetrics): DirectionRow[] {
  return [
    { key: "long", label: describeDirection("long"), stats: metrics.long },
    { key: "short", label: describeDirection("short"), stats: metrics.short },
  ];
}

/** 每個 UTC 月份的報酬，照後端的順序（由舊到新）；報告沒有這一段時是空的。 */
export function listMonthlyRows(metrics: BacktestMetrics): MonthlyReturn[] {
  return metrics.monthly_returns ?? [];
}

/** 一項交易成本：金額，以及它占起始資金的比例。 */
export interface CostRow {
  key: string;
  label: string;
  amount: number | null;
  /** 已經是百分比的值。 */
  returnPct: number | null;
}

/** 手續費、滑價與點差、資金費率與合計；報告沒有成本的明細時是空的。 */
export function listCostRows(metrics: BacktestMetrics): CostRow[] {
  const { costs } = metrics;
  if (costs === null) {
    return [];
  }
  return [
    { key: "fees", label: "手續費", amount: costs.fees, returnPct: costs.fees_return_pct },
    {
      key: "slippage",
      label: "滑價與點差",
      amount: costs.slippage,
      returnPct: costs.slippage_return_pct,
    },
    {
      key: "funding",
      label: "資金費率",
      amount: costs.funding,
      returnPct: costs.funding_return_pct,
    },
    { key: "total", label: "合計", amount: costs.total, returnPct: costs.total_return_pct },
  ];
}

/** 一種結果發生了幾次。 */
export interface CountRow {
  /** 後端的代碼。 */
  key: string;
  label: string;
  count: number;
}

/**
 * 「代碼 → 次數」整理成由多到少的列（次數相同時維持後端的順序）。
 *
 * @param describe 代碼在畫面上的名稱
 */
export function listCountRows(
  counts: Readonly<Record<string, number>> | null,
  describe: (code: string) => string,
): CountRow[] {
  return Object.entries(counts ?? {})
    .map(([key, count]) => ({ key, label: describe(key), count }))
    .sort((a, b) => b.count - a.count);
}
