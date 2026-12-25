/** 後端代碼對應的中文名稱。沒有對應的代碼（後端之後新增的）直接顯示代碼本身。 */

export const SYNC_DATA_TYPE_LABELS: Readonly<Record<string, string>> = {
  candles: "K 線",
  instrument: "合約規格",
  funding_rate: "資金費率",
  open_interest: "未平倉量",
  order_book: "委託簿",
};

export const SYNC_MODE_LABELS: Readonly<Record<string, string>> = {
  incremental: "增量",
  backfill: "回補",
  snapshot: "快照",
  import: "匯入",
};

export const CAPABILITY_LABELS: Readonly<Record<string, string>> = {
  candles: "K 線",
  instruments: "合約規格",
  funding_rate: "資金費率",
  open_interest: "未平倉量",
  open_interest_history: "未平倉量歷史",
  long_short_ratio: "多空比",
  liquidations: "強制平倉",
  order_book: "委託簿",
  ticker: "即時報價",
};

export function labelFor(labels: Readonly<Record<string, string>>, code: string): string {
  return labels[code] ?? code;
}
