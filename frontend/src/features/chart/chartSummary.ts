import { formatCount, formatUtcMinute } from "@/lib/format";
import { symbolKey } from "@/lib/marketSymbols";
import type { ResourceView } from "@/lib/resourceView";
import type { MarketSymbol, Timeframe } from "@/types/market";

import type { CandleBar } from "./candleBars";

const MS_PER_SECOND = 1000;

/** 還沒有選擇時間框架時使用的預設值。 */
export const DEFAULT_CHART_TIMEFRAME: Timeframe = "1H";

/** 使用者選的標的；沒有選（或選的已經不在清單裡）就用清單的第一個。清單是空的回傳 null。 */
export function resolveSymbol(
  symbols: readonly MarketSymbol[],
  selectedKey: string | null,
): MarketSymbol | null {
  return symbols.find((symbol) => symbolKey(symbol) === selectedKey) ?? symbols[0] ?? null;
}

/** K 線的時間（UTC epoch 秒）格式化成 `YYYY-MM-DD HH:mm UTC`。 */
export function formatBarTime(epochSeconds: number): string {
  return formatUtcMinute(epochSeconds * MS_PER_SECOND);
}

/** 目前載入的範圍，數字都由 K 線本身算出來。 */
export function summarizeBars(bars: readonly CandleBar[]): string {
  const first = bars[0];
  const last = bars[bars.length - 1];
  if (first === undefined || last === undefined) {
    return "這個標的與時間框架還沒有 K 線資料。";
  }
  const range = `${formatBarTime(first.time)} → ${formatBarTime(last.time)}`;
  return `已載入 ${formatCount(bars.length)} 根 K 線：${range}。`;
}

/** 頁面標題下方的說明：載入中、取得失敗、有資料三種情況各有一句。 */
export function describeChart(view: ResourceView<readonly CandleBar[]>): string {
  switch (view.kind) {
    case "loading":
      return "正在載入 K 線…";
    case "error":
      return "目前無法取得 K 線。";
    case "ready":
      return summarizeBars(view.data);
  }
}
