import type { TradeOutcome, TradeQuery } from "@/types/backtest";

/** 交易表格一頁的筆數（後端的上限是 500）。 */
export const TRADE_PAGE_SIZE = 25;

/** 交易可以依損益篩選成這兩種；順序是選單的順序。 */
export const TRADE_OUTCOMES: readonly TradeOutcome[] = ["win", "loss"];

/** 交易表格的篩選條件；空字串表示不篩選。篩選由後端執行。 */
export interface TradeFilterValues {
  symbol: string;
  direction: string;
  /** Setup 定義的名稱。 */
  definition: string;
  exitReason: string;
  /** 只看獲利的還是虧損的交易。 */
  outcome: TradeOutcome | "";
}

export const EMPTY_TRADE_FILTERS: TradeFilterValues = {
  symbol: "",
  direction: "",
  definition: "",
  exitReason: "",
  outcome: "",
};

/** 有沒有設定任何篩選條件：決定「沒有交易」要說成策略沒有交易，還是沒有符合條件的。 */
export function hasActiveTradeFilters(filters: TradeFilterValues): boolean {
  return Object.values(filters).some((value) => value !== "");
}

/** 一頁交易的查詢條件：沒有設定的篩選不會出現在請求裡。 */
export function buildTradeQuery(
  variant: string,
  filters: TradeFilterValues,
  offset: number,
): TradeQuery {
  return {
    variant,
    limit: TRADE_PAGE_SIZE,
    offset,
    ...(filters.symbol === "" ? {} : { symbol: filters.symbol }),
    ...(filters.direction === "" ? {} : { direction: filters.direction }),
    ...(filters.definition === "" ? {} : { definition: filters.definition }),
    ...(filters.exitReason === "" ? {} : { exitReason: filters.exitReason }),
    ...(filters.outcome === "" ? {} : { outcome: filters.outcome }),
  };
}
