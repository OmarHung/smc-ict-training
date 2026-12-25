import type { DealingRange, LiquidityLevel, TradingSession, Zone } from "@/types/analysis";
import type { Setup } from "@/types/dataset";

import {
  findEndIndex,
  findLastOpenBefore,
  findStartIndex,
  toEpochSeconds,
  type BarLookup,
} from "./barLookup";

/** 一個標記在圖上存在的期間：從哪一根 K 線到哪一根（都包含）。 */
export interface BarSpan {
  fromIndex: number;
  toIndex: number;
}

function toSpan(fromIndex: number | null, toIndex: number | null): BarSpan | null {
  if (fromIndex === null || toIndex === null || toIndex < fromIndex) {
    return null;
  }
  return { fromIndex, toIndex };
}

/**
 * 區域開始的那一根。
 * 反轉而來的區域（Inverse FVG、Breaker）的 `candle_time` 沿用原本的區域，
 * 它其實是在 `confirmed_at`（原本的區域失效）那一根收盤時才出現的。
 */
function findZoneStart(zone: Zone, lookup: BarLookup): number | null {
  if (zone.origin_zone_id === null) {
    return findStartIndex(lookup, zone.candle_time);
  }
  const firstIndex = lookup.lastIndex === null ? null : 0;
  return findEndIndex(lookup, zone.confirmed_at) ?? firstIndex;
}

/**
 * 區域存在的期間：從形成的那一根到失效或過期的那一根；還有效的畫到最後一根。
 * 整段都在載入的 K 線之外時回傳 null。
 */
export function resolveZoneSpan(zone: Zone, lookup: BarLookup): BarSpan | null {
  const endedAt = zone.invalidated_at ?? zone.expired_at;
  return toSpan(findZoneStart(zone, lookup), findEndIndex(lookup, endedAt));
}

/** 流動性價位存在的期間：從它的 K 線到被取走（raided）的那一根；還沒被取走的畫到最後一根。 */
export function resolveLevelSpan(level: LiquidityLevel, lookup: BarLookup): BarSpan | null {
  return toSpan(findStartIndex(lookup, level.candle_time), findEndIndex(lookup, level.raided_at));
}

/** Dealing Range 的期間：從高點與低點之中較早的那一根，畫到最後一根。 */
export function resolveDealingRangeSpan(range: DealingRange, lookup: BarLookup): BarSpan | null {
  const isLowFirst = toEpochSeconds(range.low_time) <= toEpochSeconds(range.high_time);
  const startTime = isLowFirst ? range.low_time : range.high_time;
  return toSpan(findStartIndex(lookup, startTime), lookup.lastIndex);
}

/**
 * 時段在圖上的期間：開盤時間落在 `start_time`（含）到 `end_time`（不含）之間的 K 線。
 * 只有一部分在載入範圍內時，是載入的那一段；這段時間沒有任何載入的 K 線時回傳 null，
 * 不會把方框畫到鄰近的 K 線上。
 */
export function resolveSessionSpan(session: TradingSession, lookup: BarLookup): BarSpan | null {
  return toSpan(
    findStartIndex(lookup, session.start_time),
    findLastOpenBefore(lookup, session.end_time),
  );
}

/**
 * Setup 的結果變成已知的時刻：有成交的是出場時間，沒有成交的是標籤確定的時間，
 * 兩者都還沒有（沒有標籤，或資料到此為止）就是它到期的時間。
 */
function resolveSetupEnd(setup: Setup): string {
  return setup.label?.exit_time ?? setup.label?.label_end_time ?? setup.expires_at;
}

/**
 * Setup 在圖上的期間：從成立（`detected_at`，完成型態那一根的收盤）之後的第一根，
 * 到結果確定的那一根；結果還沒確定的畫到最後一根。
 * 成立之後還沒有下一根 K 線、或一成立結果就確定時，畫在完成型態的那一根上，圖上才看得到它。
 * 在第一根載入的 K 線收盤之前就結束的回傳 null。
 */
export function resolveSetupSpan(setup: Setup, lookup: BarLookup): BarSpan | null {
  const endIndex = findEndIndex(lookup, resolveSetupEnd(setup));
  if (endIndex === null) {
    return null;
  }
  const startIndex = findStartIndex(lookup, setup.detected_at) ?? endIndex;
  return { fromIndex: Math.min(startIndex, endIndex), toIndex: endIndex };
}

export function containsBar(span: BarSpan, index: number): boolean {
  return index >= span.fromIndex && index <= span.toIndex;
}
