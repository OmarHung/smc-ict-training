import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { compareTimeframes } from "@/lib/timeframes";
import type { Coverage } from "@/types/market";

/** 依交易所、標的、時間框架（由短到長）排列；不改動原本的陣列。 */
export function sortCoverage(coverage: readonly Coverage[]): Coverage[] {
  return [...coverage].sort(
    (a, b) =>
      a.exchange.localeCompare(b.exchange) ||
      a.symbol.localeCompare(b.symbol) ||
      compareTimeframes(a.timeframe, b.timeframe),
  );
}

/** 所有「標的 × 時間框架」的 K 線總筆數。 */
export function countCandles(coverage: readonly Coverage[]): number {
  return coverage.reduce((total, row) => total + row.total_rows, 0);
}

/** 有資料的標的數量（同一個代碼在不同交易所算不同的標的）。 */
export function countSymbols(coverage: readonly Coverage[]): number {
  return new Set(coverage.map((row) => `${row.exchange}:${row.symbol}`)).size;
}

/** 一句話的結論，數字都由覆蓋範圍算出來。 */
export function summarizeCoverage(coverage: readonly Coverage[]): string {
  if (coverage.length === 0) {
    return "資料庫裡還沒有任何 K 線。";
  }
  const symbols = formatCount(countSymbols(coverage));
  const series = formatCount(coverage.length);
  return `${symbols} 個標的、${series} 組時間框架，共 ${formatCount(countCandles(coverage))} 根 K 線。`;
}

/** 頁面標題下方的說明：載入中、連不上、正常三種情況各有一句。 */
export function describeMarketData(view: ResourceView<readonly Coverage[]>): string {
  switch (view.kind) {
    case "loading":
      return "正在讀取已收集的資料範圍…";
    case "error":
      return "目前無法取得資料覆蓋範圍，無法確認已收集的資料。";
    case "ready":
      return summarizeCoverage(view.data);
  }
}
