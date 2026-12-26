import type { LabelOutcome, SampleQuery, SplitRole, TradeDirection } from "@/types/dataset";

/** 樣本表格一頁的筆數（後端的上限是 1000）。 */
export const SAMPLE_PAGE_SIZE = 25;

/** 樣本表格的篩選條件；空字串表示不篩選。 */
export interface SampleFilterValues {
  split: SplitRole | "";
  outcome: LabelOutcome | "";
  direction: TradeDirection | "";
  /** Setup 定義的名稱。 */
  definition: string;
}

export const INITIAL_SAMPLE_FILTERS: SampleFilterValues = {
  split: "",
  outcome: "",
  direction: "",
  definition: "",
};

export function hasActiveFilters(filters: SampleFilterValues): boolean {
  return Object.values(filters).some((value) => value !== "");
}

/** 一頁樣本的查詢條件：沒有設定的篩選不會出現在請求裡。 */
export function buildSampleQuery(filters: SampleFilterValues, offset: number): SampleQuery {
  return {
    limit: SAMPLE_PAGE_SIZE,
    offset,
    ...(filters.split === "" ? {} : { split: filters.split }),
    ...(filters.outcome === "" ? {} : { outcome: filters.outcome }),
    ...(filters.direction === "" ? {} : { direction: filters.direction }),
    ...(filters.definition === "" ? {} : { definition: filters.definition }),
  };
}

/** 分頁的說明與「還有沒有下一頁」和其他分頁表格共用。 */
export { describePage, hasNextPage } from "@/lib/pagination";
