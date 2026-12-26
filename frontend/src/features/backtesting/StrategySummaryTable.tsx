import { DataTable } from "@/components/DataTable";
import type { BacktestResultSummary } from "@/types/backtest";

import { CostNotice } from "./HonestyNotices";
import { STRATEGY_COLUMNS } from "./strategyColumns";

/** 有結果的回測才會顯示這個表格，載入中的佔位列用不到。 */
const SKELETON_ROW_COUNT = 0;

type StrategySummaryTableProps = {
  /** 同一個回測的每一個策略（基準與各個 AI 過濾）。 */
  results: readonly BacktestResultSummary[];
  /** 表格的名稱，給輔助科技用，例如「rule-2026 的策略摘要」。 */
  label: string;
};

/**
 * 一個回測裡每個策略的摘要，並排在一起比較：交易筆數、淨損益、報酬率、最大回撤、
 * 勝率、獲利因子、平均 R、Sharpe 與結論。
 * 數字正上方一定有「已扣除哪些成本」的說明；只要有一個策略沒有扣成本，就不說「已扣除」。
 */
export function StrategySummaryTable({ results, label }: StrategySummaryTableProps) {
  const areCostsIncluded = results.every((result) => result.costs_included);

  return (
    <div className="flex min-w-0 flex-col gap-2">
      {/* 說明與表格的第一欄對齊：表格的儲存格自己帶著卡片的內距。 */}
      <div className="px-card">
        <CostNotice costsIncluded={areCostsIncluded} />
      </div>
      <DataTable
        columns={STRATEGY_COLUMNS}
        emptyMessage="這個回測沒有任何策略的結果。"
        getRowKey={(result) => result.id}
        label={label}
        minWidthClass="min-w-260"
        rows={results}
        skeletonRowCount={SKELETON_ROW_COUNT}
      />
    </div>
  );
}
