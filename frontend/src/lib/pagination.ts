import { formatCount } from "./format";

/** 後端分頁查詢的 `meta`：符合條件的總筆數、一頁幾筆、從第幾筆開始（由 0 起算）。 */
export interface PageMeta {
  total: number;
  limit: number;
  offset: number;
}

/**
 * 這一頁是第幾筆到第幾筆、符合條件的總共幾筆。
 *
 * @param rowCount 這一頁實際回傳的筆數（最後一頁可能不滿一頁）
 */
export function describePage(meta: PageMeta, rowCount: number): string {
  const total = `共 ${formatCount(meta.total)} 筆`;
  if (rowCount === 0) {
    return total;
  }
  const first = formatCount(meta.offset + 1);
  const last = formatCount(meta.offset + rowCount);
  return `第 ${first}–${last} 筆，${total}`;
}

/** 這一頁之後還有沒有資料。 */
export function hasNextPage(meta: PageMeta): boolean {
  return meta.offset + meta.limit < meta.total;
}
