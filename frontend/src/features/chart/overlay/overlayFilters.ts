import type { Zone } from "@/types/analysis";

import type { OverlayItem } from "./overlayItems";
import { isSupported, type EvidenceScope } from "./patternEvidence";

/**
 * 圖上標記的顯示篩選。只決定已經取得的結果畫不畫，不會改變查詢；
 * 被篩掉的標記不畫，點選時也不會出現在明細裡。
 */
export const OVERLAY_FILTERS = ["nearbyZonesOnly", "activeZonesOnly", "supportedOnly"] as const;

export type OverlayFilter = (typeof OVERLAY_FILTERS)[number];

export const OVERLAY_FILTER_LABELS: Record<OverlayFilter, string> = {
  nearbyZonesOnly: "只看現價附近的區域",
  activeZonesOnly: "隱藏已回測的區域",
  supportedOnly: "只看 ★ 的型態",
};

/** 現價上方與下方各留幾個最近的區域。 */
export const NEARBY_ZONES_PER_SIDE = 5;

/** 篩選實際的行為，顯示在開關的下方。 */
export const OVERLAY_FILTERS_HINT =
  `「只看現價附近的區域」：FVG 與 Order Block / Breaker 只畫還有效、離最新價格最近的，上下各 ${NEARBY_ZONES_PER_SIDE} 個；` +
  "看以前的走勢時可以關掉。" +
  "「隱藏已回測的區域」：FVG 與 Order Block / Breaker 圖層只畫還沒被回測的區域（status = active）；" +
  "已回測（mitigated）、失效（invalidated）與過期（expired）的都不畫。" +
  "「只看 ★ 的型態」會隱藏結構突破與價格區域裡沒有 ★ 的標記；1H 圖上目前沒有畫得出來的 ★。" +
  "名稱重疊時只寫比較重要的一個，沒有寫名稱的標記點選後一樣看得到明細。";

/** 預設只畫現價附近的區域：很久以前形成、還沒失效的區域有上百個，全部畫出來看不清楚。 */
export const DEFAULT_OVERLAY_FILTERS: readonly OverlayFilter[] = ["nearbyZonesOnly"];

/** 還沒有被價格回測過的區域的狀態。 */
const UNTESTED_ZONE_STATUS = "active";

/** 逐一判斷的篩選各自留下哪些標記；「現價附近」要互相比較，另外處理。 */
const FILTER_RULES: Record<
  Exclude<OverlayFilter, "nearbyZonesOnly">,
  (item: OverlayItem, scope: EvidenceScope) => boolean
> = {
  activeZonesOnly: (item) => item.kind !== "zone" || item.zone.status === UNTESTED_ZONE_STATUS,
  supportedOnly: (item, scope) =>
    (item.kind !== "zone" && item.kind !== "break") || isSupported(item, scope),
};

function takeNearest(zones: readonly Zone[], distanceOf: (zone: Zone) => number): Zone[] {
  return zones.toSorted((a, b) => distanceOf(a) - distanceOf(b)).slice(0, NEARBY_ZONES_PER_SIDE);
}

/**
 * 還有效、而且離現價最近的區域：價格所在的全部保留，上方與下方各取幾個。
 * 其他標記不受影響。
 */
function keepNearbyZones(items: readonly OverlayItem[], price: number): OverlayItem[] {
  const open = items
    .flatMap((item) => (item.kind === "zone" ? [item.zone] : []))
    .filter((zone) => zone.invalidated_at === null && zone.expired_at === null);
  const kept = new Set([
    ...open.filter((zone) => zone.bottom <= price && price <= zone.top),
    ...takeNearest(open.filter((zone) => zone.bottom > price), (zone) => zone.bottom - price),
    ...takeNearest(open.filter((zone) => zone.top < price), (zone) => price - zone.top),
  ]);
  return items.filter((item) => item.kind !== "zone" || kept.has(item.zone));
}

/**
 * 通過所有已開啟的篩選的標記，順序不變。沒有開啟任何篩選時全部保留。
 * 「現價附近」最後才算，所以留下的是其他篩選都通過的區域裡最近的幾個。
 *
 * @param price 最新一根 K 線的收盤價；還沒有 K 線時為 null，不套用「現價附近」
 */
export function filterOverlayItems(
  items: readonly OverlayItem[],
  filters: readonly OverlayFilter[],
  scope: EvidenceScope,
  price: number | null,
): OverlayItem[] {
  const passed = items.filter((item) =>
    filters.every((filter) => filter === "nearbyZonesOnly" || FILTER_RULES[filter](item, scope)),
  );
  return price !== null && filters.includes("nearbyZonesOnly")
    ? keepNearbyZones(passed, price)
    : passed;
}
