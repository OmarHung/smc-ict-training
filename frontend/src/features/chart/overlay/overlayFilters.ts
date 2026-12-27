import type { OverlayItem } from "./overlayItems";
import { isSupported, type EvidenceScope } from "./patternEvidence";

/**
 * 圖上標記的顯示篩選。只決定已經取得的結果畫不畫，不會改變查詢；
 * 被篩掉的標記不畫，點選時也不會出現在明細裡。
 */
export const OVERLAY_FILTERS = ["activeZonesOnly", "supportedOnly"] as const;

export type OverlayFilter = (typeof OVERLAY_FILTERS)[number];

export const OVERLAY_FILTER_LABELS: Record<OverlayFilter, string> = {
  activeZonesOnly: "隱藏已回測的區域",
  supportedOnly: "只看 ★ 的型態",
};

/** 篩選實際的行為，顯示在開關的下方。 */
export const OVERLAY_FILTERS_HINT =
  "「隱藏已回測的區域」：FVG 與 Order Block / Breaker 圖層只畫還沒被回測的區域（status = active）；" +
  "已回測（mitigated）、失效（invalidated）與過期（expired）的都不畫。" +
  "「只看 ★ 的型態」會隱藏結構突破與價格區域裡沒有 ★ 的標記；1H 圖上目前沒有畫得出來的 ★。";

/** 預設不篩選：視窗內存在過的區域全部畫出來。 */
export const DEFAULT_OVERLAY_FILTERS: readonly OverlayFilter[] = [];

/** 還沒有被價格回測過的區域的狀態。 */
const UNTESTED_ZONE_STATUS = "active";

/** 每個篩選留下哪些標記。 */
const FILTER_RULES: Record<OverlayFilter, (item: OverlayItem, scope: EvidenceScope) => boolean> = {
  activeZonesOnly: (item) => item.kind !== "zone" || item.zone.status === UNTESTED_ZONE_STATUS,
  supportedOnly: (item, scope) =>
    (item.kind !== "zone" && item.kind !== "break") || isSupported(item, scope),
};

/** 通過所有已開啟的篩選的標記，順序不變。沒有開啟任何篩選時全部保留。 */
export function filterOverlayItems(
  items: readonly OverlayItem[],
  filters: readonly OverlayFilter[],
  scope: EvidenceScope,
): OverlayItem[] {
  return items.filter((item) => filters.every((filter) => FILTER_RULES[filter](item, scope)));
}
