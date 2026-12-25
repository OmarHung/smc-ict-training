import { toEpochSeconds, type BarLookup } from "./barLookup";
import type { OverlayItem } from "./overlayItems";
import {
  containsBar,
  resolveDealingRangeSpan,
  resolveLevelSpan,
  resolveSessionSpan,
  resolveSetupSpan,
  resolveZoneSpan,
  type BarSpan,
} from "./overlaySpans";
import { resolveSetupPriceRange } from "./setupDrawing";

/** 使用者在圖表上點的位置。 */
export interface OverlayClick {
  /** 被點的那一根 K 線的開盤時間（UTC epoch 秒）。 */
  time: number;
  /** 被點的價格。 */
  price: number;
  /** 價格上容許的誤差：幾個像素換算成的價格距離。 */
  tolerance: number;
}

interface ClickedBar extends OverlayClick {
  /** 被點的那一根 K 線的位置。 */
  index: number;
}

/** 被點的那一根在這段期間內，而且被點的價格落在上下緣之間（含容許誤差）。 */
function isInside(span: BarSpan | null, low: number, high: number, click: ClickedBar): boolean {
  return (
    span !== null &&
    containsBar(span, click.index) &&
    click.price >= low - click.tolerance &&
    click.price <= high + click.tolerance
  );
}

/**
 * 一個標記是否在被點的位置上：
 * - 事件（Swing、BOS / CHoCH / MSS）：發生在被點的那一根 K 線上，價格不限。
 * - 區域（FVG、Order Block…）：被點的那一根在區域存在的期間內，價格在區域的上下緣之間。
 * - 流動性價位：被點的那一根在價位存在的期間內，價格貼近那個價位。
 * - Dealing Range：被點的那一根在區間開始之後，價格在區間的高低點之間。
 * - 時段：被點的那一根在時段期間內，價格在時段的高低點之間。
 * - Setup：被點的那一根在 Setup 畫出來的期間內，價格在停損與停利之間（含進場區域）。
 */
function isHit(item: OverlayItem, lookup: BarLookup, click: ClickedBar): boolean {
  switch (item.kind) {
    case "swing":
      return toEpochSeconds(item.swing.candle_time) === click.time;
    case "break":
      return toEpochSeconds(item.structureBreak.candle_time) === click.time;
    case "zone":
      return isInside(resolveZoneSpan(item.zone, lookup), item.zone.bottom, item.zone.top, click);
    case "level":
      return isInside(resolveLevelSpan(item.level, lookup), item.level.lower, item.level.upper, click);
    case "dealingRange":
      return isInside(resolveDealingRangeSpan(item.range, lookup), item.range.low, item.range.high, click);
    case "session":
      return isInside(resolveSessionSpan(item.session, lookup), item.session.low, item.session.high, click);
    case "setup": {
      const { low, high } = resolveSetupPriceRange(item.setup);
      return isInside(resolveSetupSpan(item.setup, lookup), low, high, click);
    }
  }
}

/** 被點的位置上有哪些標記，順序與 `items` 相同。點的不是載入的 K 線時沒有任何命中。 */
export function findOverlayHits(
  items: readonly OverlayItem[],
  lookup: BarLookup,
  click: OverlayClick,
): OverlayItem[] {
  const index = lookup.indexByOpen.get(click.time);
  if (index === undefined) {
    return [];
  }
  const clickedBar: ClickedBar = { ...click, index };
  return items.filter((item) => isHit(item, lookup, clickedBar));
}
