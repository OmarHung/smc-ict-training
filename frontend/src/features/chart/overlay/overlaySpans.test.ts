import { describe, expect, test } from "vitest";

import {
  ACTIVE_FVG,
  BREAKER,
  INTACT_LEVEL,
  INVALIDATED_FVG,
  INVERSE_FVG,
  LATEST_DEALING_RANGE,
  LONDON_SESSION,
  NEW_YORK_KILLZONE,
  NEW_YORK_SESSION,
  ORDER_BLOCK,
  SILVER_BULLET,
  SWEPT_LEVEL,
} from "@/test/analysisFixtures";
import { LONG_SETUP, OPEN_SETUP, UNFILLED_SETUP } from "@/test/datasetFixtures";
import { CLOSED_CANDLES, makeHourlyCandles } from "@/test/marketFixtures";
import type { Setup } from "@/types/dataset";

import { toCandleBar } from "../candleBars";
import { createBarLookup } from "./barLookup";
import {
  containsBar,
  resolveDealingRangeSpan,
  resolveLevelSpan,
  resolveSessionSpan,
  resolveSetupSpan,
  resolveZoneSpan,
} from "./overlaySpans";

/** 12:00、13:00、14:00 三根 1H K 線（位置 0、1、2）。 */
const LOOKUP = createBarLookup(CLOSED_CANDLES.map(toCandleBar));
const NO_BARS = createBarLookup([]);

describe("resolveZoneSpan", () => {
  test("runs from the candle that formed the zone to the last bar while the zone is alive", () => {
    expect(resolveZoneSpan(ACTIVE_FVG, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 2 });
    expect(resolveZoneSpan(ORDER_BLOCK, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 2 });
  });

  test("starts at the first loaded bar when the zone formed earlier, and ends where it was invalidated", () => {
    expect(resolveZoneSpan(INVALIDATED_FVG, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 1 });
  });

  test("ends where the zone expired", () => {
    const expired = { ...ACTIVE_FVG, status: "expired", expired_at: "2026-12-25T14:00:00Z" };

    expect(resolveZoneSpan(expired, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 1 });
  });

  test("starts a reversed zone at the bar that confirmed it, not at the candle of its origin", () => {
    expect(resolveZoneSpan(INVERSE_FVG, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 2 });
    expect(resolveZoneSpan(BREAKER, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 2 });
  });

  test("starts a reversed zone at the first loaded bar when it was confirmed before the loaded range", () => {
    const earlier = { ...INVERSE_FVG, confirmed_at: "2026-12-25T10:00:00Z" };

    expect(resolveZoneSpan(earlier, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 2 });
  });

  test.each([
    ["ended before the first loaded bar closed", { invalidated_at: "2026-12-25T12:30:00Z" }],
    ["formed after the last loaded bar", { candle_time: "2026-12-25T15:00:00Z" }],
  ])("has no span when the zone %s", (_label, patch) => {
    expect(resolveZoneSpan({ ...ACTIVE_FVG, ...patch }, LOOKUP)).toBeNull();
  });

  test("has no span while no bars are loaded", () => {
    expect(resolveZoneSpan(ACTIVE_FVG, NO_BARS)).toBeNull();
  });
});

describe("resolveLevelSpan", () => {
  test("runs from the candle of the level to the last bar while the level is intact", () => {
    expect(resolveLevelSpan(INTACT_LEVEL, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 2 });
  });

  test("ends at the bar that raided the level", () => {
    expect(resolveLevelSpan(SWEPT_LEVEL, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 1 });
  });

  test("has no span when the level was raided before the loaded range", () => {
    const raidedEarlier = { ...SWEPT_LEVEL, raided_at: "2026-12-25T09:00:00Z" };

    expect(resolveLevelSpan(raidedEarlier, LOOKUP)).toBeNull();
  });
});

describe("resolveDealingRangeSpan", () => {
  test("runs from the earlier of its two swings to the last bar", () => {
    expect(resolveDealingRangeSpan(LATEST_DEALING_RANGE, LOOKUP)).toEqual({
      fromIndex: 0,
      toIndex: 2,
    });
  });

  test("starts at the later bar when the low came first", () => {
    const range = {
      ...LATEST_DEALING_RANGE,
      low_time: "2026-12-25T14:00:00Z",
      high_time: "2026-12-25T13:00:00Z",
    };

    expect(resolveDealingRangeSpan(range, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 2 });
  });

  test("has no span while no bars are loaded", () => {
    expect(resolveDealingRangeSpan(LATEST_DEALING_RANGE, NO_BARS)).toBeNull();
  });
});

describe("resolveSessionSpan", () => {
  test("covers the bars that opened from the start of the session up to, but not at, its end", () => {
    expect(resolveSessionSpan(NEW_YORK_KILLZONE, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 2 });
    expect(resolveSessionSpan(SILVER_BULLET, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 1 });
  });

  test("keeps only the loaded part of a session that began before the loaded range", () => {
    expect(resolveSessionSpan(NEW_YORK_SESSION, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 1 });
  });

  test("keeps only the loaded part of a session that ends after the loaded range", () => {
    const later = { ...NEW_YORK_KILLZONE, start_time: "2026-12-25T14:00:00Z", end_time: "2026-12-25T17:00:00Z" };

    expect(resolveSessionSpan(later, LOOKUP)).toEqual({ fromIndex: 2, toIndex: 2 });
  });

  test.each([
    ["ended before the first loaded bar", LONDON_SESSION],
    ["ended exactly when the first loaded bar opened", { ...LONDON_SESSION, end_time: "2026-12-25T12:00:00Z" }],
    [
      "started after the last loaded bar",
      { ...LONDON_SESSION, start_time: "2026-12-25T15:00:00Z", end_time: "2026-12-25T18:00:00Z" },
    ],
  ])("has no span when the session %s", (_label, session) => {
    expect(resolveSessionSpan(session, LOOKUP)).toBeNull();
  });

  test("has no span when no candle was loaded for the hours of the session", () => {
    // 12:00 與 14:00 兩根，中間的 13:00 沒有 K 線。
    const [noon, , twoPm] = makeHourlyCandles(3).map(toCandleBar);
    const gapped = createBarLookup([noon, twoPm]);

    expect(resolveSessionSpan(SILVER_BULLET, gapped)).toBeNull();
  });

  test("has no span while no bars are loaded", () => {
    expect(resolveSessionSpan(NEW_YORK_KILLZONE, NO_BARS)).toBeNull();
  });
});

describe("containsBar", () => {
  test.each([
    [0, false],
    [1, true],
    [2, true],
    [3, false],
  ])("says whether bar %i lies inside a span from 1 to 2", (index, expected) => {
    expect(containsBar({ fromIndex: 1, toIndex: 2 }, index)).toBe(expected);
  });
});

describe("resolveSetupSpan", () => {
  /** 沒有標籤的 Setup：結果還不知道，只知道什麼時候到期。 */
  function unlabelled(patch: Partial<Setup>): Setup {
    return { ...LONG_SETUP, label: null, ...patch };
  }

  test("runs from the bar that opens when the setup formed to the bar that closes when the trade ended", () => {
    expect(resolveSetupSpan(LONG_SETUP, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 2 });
  });

  test("ends when the outcome became known for a setup that never traded", () => {
    expect(resolveSetupSpan(UNFILLED_SETUP, LOOKUP)).toEqual({ fromIndex: 2, toIndex: 2 });
  });

  test("ends at its expiry while it has no label", () => {
    const expiring = unlabelled({ expires_at: "2026-12-25T14:00:00Z" });

    expect(resolveSetupSpan(expiring, LOOKUP)).toEqual({ fromIndex: 1, toIndex: 1 });
  });

  test("runs to the last loaded bar while the outcome is unknown and the expiry is still ahead", () => {
    expect(resolveSetupSpan(OPEN_SETUP, LOOKUP)).toEqual({ fromIndex: 2, toIndex: 2 });
    expect(resolveSetupSpan(unlabelled({}), LOOKUP)).toEqual({ fromIndex: 1, toIndex: 2 });
  });

  test("sits on the bar that completed it while no later bar has loaded", () => {
    const justFormed = unlabelled({ detected_at: "2026-12-25T15:00:00Z" });

    expect(resolveSetupSpan(justFormed, LOOKUP)).toEqual({ fromIndex: 2, toIndex: 2 });
  });

  test("sits on the bar that completed it when the outcome was known at once", () => {
    const immediate = unlabelled({ expires_at: LONG_SETUP.detected_at });

    expect(resolveSetupSpan(immediate, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 0 });
  });

  test("starts at the first loaded bar when the setup formed before the loaded candles", () => {
    const earlier = unlabelled({ detected_at: "2026-12-25T09:00:00Z" });

    expect(resolveSetupSpan(earlier, LOOKUP)).toEqual({ fromIndex: 0, toIndex: 2 });
  });

  test("has no span when the setup was over before the first loaded bar closed", () => {
    const over = unlabelled({
      detected_at: "2026-12-25T09:00:00Z",
      expires_at: "2026-12-25T11:00:00Z",
    });

    expect(resolveSetupSpan(over, LOOKUP)).toBeNull();
  });

  test("has no span while no candles are loaded", () => {
    expect(resolveSetupSpan(LONG_SETUP, NO_BARS)).toBeNull();
  });
});
