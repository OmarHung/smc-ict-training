import type { StatusPresentation } from "@/lib/status";
import { compareTimeframes } from "@/lib/timeframes";
import type { Snapshot, SnapshotTimeframe, TimeframeSummary } from "@/types/analysis";

import { labelFor, PREMIUM_DISCOUNT_LABELS } from "./labels";

/** 方向的呈現方式：多 / 空用綠 / 紅，中性用中性色。 */
const DIRECTION_PRESENTATION: Readonly<Record<string, StatusPresentation>> = {
  bullish: { label: "偏多 Bullish", tone: "positive" },
  bearish: { label: "偏空 Bearish", tone: "negative" },
  neutral: { label: "中性 Neutral", tone: "neutral" },
};

const PERCENT_SCALE = 100;
const PERCENT_FRACTION_DIGITS = 1;

/** 快照裡的一個時間框架。 */
export interface SnapshotRow {
  timeframe: string;
  summary: SnapshotTimeframe;
}

/** 各時間框架由大到小排列（後端回傳的是字母順序）：先看大方向，再看小時間框架。 */
export function listSnapshotRows(snapshot: Snapshot): SnapshotRow[] {
  return Object.entries(snapshot.timeframes)
    .map(([timeframe, summary]) => ({ timeframe, summary }))
    .sort((a, b) => compareTimeframes(b.timeframe, a.timeframe));
}

/**
 * `market_bias` 預設由「有分析結果的最大時間框架」決定（這個頁面沒有指定 `bias_timeframes`）。
 * 後端的回應沒有說明用了哪一個，這裡依相同的規則從回應裡推得。
 */
export function findBiasTimeframe(snapshot: Snapshot): string | null {
  return listSnapshotRows(snapshot)[0]?.timeframe ?? null;
}

/** 方向代碼的標籤與色調；還不知道方向時回傳 null，不認得的代碼原樣顯示。 */
export function presentDirection(code: string | null): StatusPresentation | null {
  if (code === null) {
    return null;
  }
  return DIRECTION_PRESENTATION[code] ?? { label: code, tone: "muted" };
}

/** 最後收盤價在 Dealing Range 中的位置（0% = 低點、100% = 高點，可能超出）。 */
export function describeRangePosition(position: number | null): string | null {
  return position === null
    ? null
    : `${(position * PERCENT_SCALE).toFixed(PERCENT_FRACTION_DIGITS)}%`;
}

/** 結構代碼（`HH_HL`）寫成 `HH / HL`：外部結構最近的 Swing High 與 Swing Low 的標籤。 */
export function describeStructure(structure: string | null): string | null {
  return structure === null ? null : structure.replaceAll("_", " / ");
}

type RangeState = Pick<TimeframeSummary, "premium_discount" | "range_position" | "in_ote">;

/**
 * 最後收盤價相對於 Dealing Range 的位置：`Premium · 50.4%`，在 OTE 內時加上 `· OTE`。
 * 還沒有 Dealing Range 時回傳 null。
 */
export function describePremiumDiscount(summary: RangeState): string | null {
  if (summary.premium_discount === null) {
    return null;
  }
  const parts = [
    labelFor(PREMIUM_DISCOUNT_LABELS, summary.premium_discount),
    describeRangePosition(summary.range_position),
    summary.in_ote === true ? "OTE" : null,
  ];
  return parts.filter((part) => part !== null).join(" · ");
}

/** 頁面上的一句說明：涵蓋幾個時間框架，並提醒它們的時間點不一定相同。 */
export function describeSnapshot(snapshot: Snapshot): string {
  const count = Object.keys(snapshot.timeframes).length;
  return `${count} 個時間框架，各自取最新完成的分析；每一列的 as_of 可能不同。`;
}
