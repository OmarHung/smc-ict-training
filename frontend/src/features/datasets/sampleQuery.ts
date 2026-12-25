import { formatCount } from "@/lib/format";
import type {
  LabelOutcome,
  SampleQuery,
  SamplesMeta,
  SplitRole,
  TradeDirection,
} from "@/types/dataset";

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

/**
 * 這一頁是第幾筆到第幾筆、符合條件的總共幾筆。
 *
 * @param rowCount 這一頁實際回傳的筆數（最後一頁可能不滿一頁）
 */
export function describePage(meta: SamplesMeta, rowCount: number): string {
  const total = `共 ${formatCount(meta.total)} 筆`;
  if (rowCount === 0) {
    return total;
  }
  const first = formatCount(meta.offset + 1);
  const last = formatCount(meta.offset + rowCount);
  return `第 ${first}–${last} 筆，${total}`;
}

/** 這一頁之後還有沒有資料。 */
export function hasNextPage(meta: SamplesMeta): boolean {
  return meta.offset + meta.limit < meta.total;
}
