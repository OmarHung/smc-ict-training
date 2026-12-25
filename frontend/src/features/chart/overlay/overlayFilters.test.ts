import { describe, expect, test } from "vitest";

import {
  ACTIVE_FVG,
  BREAKER,
  BULLISH_BOS,
  INTACT_LEVEL,
  INVALIDATED_FVG,
  INVERSE_FVG,
  NEW_YORK_KILLZONE,
  ORDER_BLOCK,
} from "@/test/analysisFixtures";
import type { Zone } from "@/types/analysis";

import {
  DEFAULT_OVERLAY_FILTERS,
  filterOverlayItems,
  OVERLAY_FILTER_LABELS,
  OVERLAY_FILTERS,
} from "./overlayFilters";
import type { OverlayItem } from "./overlayItems";

function zoneItem(zone: Zone, layer: "fvg" | "orderBlocks" = "fvg"): OverlayItem {
  return { kind: "zone", layer, zone };
}

const EXPIRED_FVG: Zone = { ...ACTIVE_FVG, id: 11060, status: "expired", expired_at: "2026-12-25T14:00:00Z" };

/** 四種狀態的區域各一：active、mitigated、invalidated、expired，以及反轉而來的兩個 active 區域。 */
const ZONES: OverlayItem[] = [
  zoneItem(ACTIVE_FVG),
  zoneItem(INVALIDATED_FVG),
  zoneItem(INVERSE_FVG),
  zoneItem(EXPIRED_FVG),
  zoneItem(ORDER_BLOCK, "orderBlocks"),
  zoneItem(BREAKER, "orderBlocks"),
];

const OTHERS: OverlayItem[] = [
  { kind: "break", layer: "breaks", structureBreak: BULLISH_BOS },
  { kind: "level", layer: "liquidity", level: INTACT_LEVEL },
  { kind: "session", layer: "killzones", session: NEW_YORK_KILLZONE },
];

describe("overlay filters", () => {
  test("offers one filter, which hides the zones that were already tested, and starts with it off", () => {
    expect(OVERLAY_FILTERS.map((filter) => OVERLAY_FILTER_LABELS[filter])).toEqual([
      "隱藏已回測的區域",
    ]);
    expect(DEFAULT_OVERLAY_FILTERS).toEqual([]);
  });
});

describe("filterOverlayItems", () => {
  test("keeps every item while no filter is on", () => {
    const items = [...ZONES, ...OTHERS];

    expect(filterOverlayItems(items, [])).toEqual(items);
  });

  test("keeps only the zones that are still active once tested zones are hidden", () => {
    const kept = filterOverlayItems(ZONES, ["activeZonesOnly"]);

    expect(kept).toEqual([zoneItem(ACTIVE_FVG), zoneItem(INVERSE_FVG), zoneItem(BREAKER, "orderBlocks")]);
  });

  test.each(["mitigated", "invalidated", "expired"])("hides a zone whose status is %s", (status) => {
    const zone = zoneItem({ ...ACTIVE_FVG, status });

    expect(filterOverlayItems([zone], ["activeZonesOnly"])).toEqual([]);
  });

  test("never hides anything that is not a zone", () => {
    expect(filterOverlayItems(OTHERS, ["activeZonesOnly"])).toEqual(OTHERS);
  });

  test("returns a new list and leaves the given one as it was", () => {
    const items = [...ZONES];

    const kept = filterOverlayItems(items, ["activeZonesOnly"]);

    expect(kept).not.toBe(items);
    expect(items).toEqual(ZONES);
  });
});
