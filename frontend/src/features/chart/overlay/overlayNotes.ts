import { formatCount, formatUtcMinute } from "@/lib/format";
import type { DealingRange } from "@/types/analysis";

import type { CandleBar } from "../candleBars";
import { toEpochSeconds } from "./barLookup";
import { listOverlayItems, type OverlayData, type SessionLayer } from "./overlayItems";
import {
  OVERLAY_LAYER_LABELS,
  OVERLAY_SOURCE_LABELS,
  type OverlayLayer,
  type OverlaySource,
} from "./overlayLayers";

/** 一個結果來源是否被筆數上限截斷（後端在 `meta.truncated` 回報）。 */
export interface SourceTruncation {
  source: OverlaySource;
  isTruncated: boolean;
}

/**
 * 有來源的結果超過筆數上限時的提示；沒有任何來源被截斷時回傳 null。
 * 後端保留的是最新的幾筆，所以缺的是較早的 K 線上的標記。
 *
 * @param limit 查詢時使用的筆數上限
 */
export function describeTruncation(
  sources: readonly SourceTruncation[],
  limit: number,
): string | null {
  const truncated = sources.filter((entry) => entry.isTruncated);
  if (truncated.length === 0) {
    return null;
  }
  const names = truncated.map((entry) => OVERLAY_SOURCE_LABELS[entry.source]).join("、");
  return `${names} 的結果超過筆數上限，每一類只顯示最新的 ${formatCount(limit)} 筆；較早的 K 線上可能缺少標記。`;
}

/** 最後一根已收盤的 K 線；尚未收盤的那一根不會有分析結果。 */
function findLastClosedBar(bars: readonly CandleBar[]): CandleBar | null {
  for (let index = bars.length - 1; index >= 0; index -= 1) {
    if (bars[index].isClosed) {
      return bars[index];
    }
  }
  return null;
}

/**
 * 圖上有分析之後才收盤的 K 線時的提示：那些 K 線上沒有標記不是因為沒有型態，而是還沒分析到。
 *
 * @param analysedUntil 這次分析處理到的時刻（最後一根已處理 K 線的收盤時間）
 */
export function describeAnalysisGap(
  analysedUntil: string | null,
  bars: readonly CandleBar[],
): string | null {
  const lastClosedBar = findLastClosedBar(bars);
  if (analysedUntil === null || lastClosedBar === null) {
    return null;
  }
  if (lastClosedBar.closeTime <= toEpochSeconds(analysedUntil)) {
    return null;
  }
  return `分析只到 ${formatUtcMinute(analysedUntil)}，之後的 K 線沒有分析結果。`;
}

/** Premium / Discount 圖層畫的是哪一筆 Dealing Range。 */
export function describeDealingRange(range: DealingRange | null): string {
  if (range === null) {
    return "這次分析還沒有 Dealing Range，Premium / Discount 沒有可以畫的內容。";
  }
  return `Premium / Discount 只畫最新的一筆 Dealing Range，確認於 ${formatUtcMinute(range.confirmed_at)}。`;
}

const SESSION_LAYERS: readonly SessionLayer[] = ["sessions", "killzones"];

/**
 * 時段的圖層開著、結果也回來了，這次分析卻沒有那一類時段時的說明；其餘情況回傳 null。
 * 圖上空白不是因為還沒讀到，而是分析本來就沒有回報（例如時間框架對不上時段的邊界）。
 */
export function describeEmptySessionLayers(
  data: OverlayData,
  layers: readonly OverlayLayer[],
): string | null {
  if (data.sessions === null) {
    return null;
  }
  const empty = SESSION_LAYERS.filter(
    (layer) => layers.includes(layer) && listOverlayItems(data, [layer]).length === 0,
  );
  if (empty.length === 0) {
    return null;
  }
  const names = empty.map((layer) => OVERLAY_LAYER_LABELS[layer]).join("、");
  return (
    `${names} 在載入的 K 線範圍內沒有已經結束的時段。` +
    "時間框架對不上時段的起訖時間時（例如 1D），分析不會回報那個時段。"
  );
}
