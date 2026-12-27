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

const SCOPE = { symbol: "BTC-USDT-SWAP", timeframe: "1H" } as const;
const PRICE = 49015;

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
  test("offers three filters and starts with only the zones near the price", () => {
    expect(OVERLAY_FILTERS.map((filter) => OVERLAY_FILTER_LABELS[filter])).toEqual([
      "只看現價附近的區域",
      "隱藏已回測的區域",
      "只看 ★ 的型態",
    ]);
    expect(DEFAULT_OVERLAY_FILTERS).toEqual(["nearbyZonesOnly"]);
  });
});

describe("filterOverlayItems", () => {
  test("keeps every item while no filter is on", () => {
    const items = [...ZONES, ...OTHERS];

    expect(filterOverlayItems(items, [], SCOPE, PRICE)).toEqual(items);
  });

  test("keeps only the zones that are still active once tested zones are hidden", () => {
    const kept = filterOverlayItems(ZONES, ["activeZonesOnly"], SCOPE, PRICE);

    expect(kept).toEqual([zoneItem(ACTIVE_FVG), zoneItem(INVERSE_FVG), zoneItem(BREAKER, "orderBlocks")]);
  });

  test.each(["mitigated", "invalidated", "expired"])("hides a zone whose status is %s", (status) => {
    const zone = zoneItem({ ...ACTIVE_FVG, status });

    expect(filterOverlayItems([zone], ["activeZonesOnly"], SCOPE, PRICE)).toEqual([]);
  });

  test("never hides anything that is not a zone", () => {
    expect(filterOverlayItems(OTHERS, ["activeZonesOnly"], SCOPE, PRICE)).toEqual(OTHERS);
  });

  test("keeps only starred breaks and zones, and leaves the other layers alone", () => {
    const starred: OverlayItem = {
      kind: "break",
      layer: "breaks",
      structureBreak: { ...BULLISH_BOS, with_displacement: true },
    };
    const items = [starred, ...ZONES, ...OTHERS];
    const others = OTHERS.filter((item) => item.kind !== "break");

    const fourHourly = filterOverlayItems(items, ["supportedOnly"], { ...SCOPE, timeframe: "4H" }, PRICE);

    expect(fourHourly).toEqual([starred, ...others]);
    expect(filterOverlayItems(items, ["supportedOnly"], SCOPE, PRICE)).toEqual(others);
  });

  describe("near the price", () => {
    const at = (id: number, bottom: number, patch: Partial<Zone> = {}) =>
      zoneItem({ ...ACTIVE_FVG, id, bottom, top: bottom + 10, ...patch });
    const ids = (items: OverlayItem[]) => items.map((item) => (item.kind === "zone" ? item.zone.id : item.kind));
    const above = [1, 2, 3, 4, 5, 6, 7].map((step) => at(step, 100 + step * 20));
    const below = [11, 12, 13, 14, 15, 16].map((step) => at(step, 100 - (step - 10) * 20));

    test("keeps the zone the price is in and the five nearest on each side, in the given order", () => {
      const items = [...above.toReversed(), at(20, 95), ...below, ...OTHERS];

      const kept = filterOverlayItems(items, ["nearbyZonesOnly"], SCOPE, 100);

      expect(ids(kept)).toEqual([5, 4, 3, 2, 1, 20, 11, 12, 13, 14, 15, "break", "level", "session"]);
    });

    test("leaves out ended zones without letting them use up a place", () => {
      const ended = [
        at(21, 111, { status: "invalidated", invalidated_at: "2026-12-25T14:00:00Z" }),
        at(22, 112, { status: "expired", expired_at: "2026-12-25T14:00:00Z" }),
      ];

      expect(ids(filterOverlayItems([...ended, ...above], ["nearbyZonesOnly"], SCOPE, 100))).toEqual([1, 2, 3, 4, 5]);
    });

    test("counts only zones that pass the other filters", () => {
      const tested = at(1, 120, { status: "mitigated" });
      const items = [tested, ...above.slice(1)];

      expect(ids(filterOverlayItems(items, ["nearbyZonesOnly", "activeZonesOnly"], SCOPE, 100))).toEqual([2, 3, 4, 5, 6]);
    });

    test("keeps everything while there is no price yet", () => {
      expect(filterOverlayItems(above, ["nearbyZonesOnly"], SCOPE, null)).toEqual(above);
    });
  });

  test("returns a new list and leaves the given one as it was", () => {
    const items = [...ZONES];

    const kept = filterOverlayItems(items, ["activeZonesOnly"], SCOPE, PRICE);

    expect(kept).not.toBe(items);
    expect(items).toEqual(ZONES);
  });
});
