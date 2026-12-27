import { describe, expect, test } from "vitest";

import {
  ACTIVE_FVG,
  BEARISH_MSS,
  BREAKER,
  BULLISH_BOS,
  EXTERNAL_SWING_HIGH,
  INTACT_LEVEL,
  INTERNAL_SWING_HIGH,
  INVALIDATED_FVG,
  INVERSE_FVG,
  LATEST_DEALING_RANGE,
  NEW_YORK_KILLZONE,
  NEW_YORK_SESSION,
  ORDER_BLOCK,
  SILVER_BULLET,
  SWEPT_LEVEL,
} from "@/test/analysisFixtures";

import { describeOverlayItem } from "./overlayDetails";

/** BTC-USDT-SWAP 的 tick size 是 0.1：價格顯示一位小數。 */
const PRECISION = 1;
const SCOPE = { symbol: "BTC-USDT-SWAP", timeframe: "1H" } as const;

describe("describeOverlayItem", () => {
  test("describes a break with its times, the broken level and the flags it was judged by", () => {
    const detail = describeOverlayItem(
      { kind: "break", layer: "breaks", structureBreak: BULLISH_BOS },
      PRECISION,
      SCOPE,
    );

    expect(detail).toEqual({
      key: "break:bos:external:bullish:2026-12-25T14:00:00Z",
      concept: "Bullish BOS",
      rows: [
        { label: "發生時間", value: "2026-12-25 14:00 UTC" },
        { label: "確認時間", value: "2026-12-25 15:00 UTC" },
        { label: "被突破的價位", value: "49,030.0" },
      ],
      basis: [
        { label: "scope", value: "external" },
        { label: "trend_before", value: "bullish" },
        { label: "with_displacement", value: "否" },
        { label: "after_sweep", value: "否" },
        { label: "level_time", value: "2026-12-25 12:00 UTC" },
      ],
      status: [],
      evidence: { kind: "untested" },
    });
  });

  test("says yes for the flags that are set, and names a shift as an mss", () => {
    const detail = describeOverlayItem(
      { kind: "break", layer: "breaks", structureBreak: BEARISH_MSS },
      PRECISION,
      SCOPE,
    );

    expect(detail.concept).toBe("Bearish MSS");
    expect(detail.basis).toContainEqual({ label: "with_displacement", value: "是" });
  });

  test("leaves out the trend before a break when the backend did not know it", () => {
    const structureBreak = { ...BULLISH_BOS, trend_before: null };

    const detail = describeOverlayItem({ kind: "break", layer: "breaks", structureBreak }, PRECISION, SCOPE);

    expect(detail.basis.map((fact) => fact.label)).not.toContain("trend_before");
  });

  test("describes a swing with its price, scope and label", () => {
    const detail = describeOverlayItem(
      { kind: "swing", layer: "swings", swing: EXTERNAL_SWING_HIGH },
      PRECISION,
      SCOPE,
    );

    expect(detail).toEqual({
      key: "swing:external:high:2026-12-25T13:00:00Z",
      concept: "Swing High",
      rows: [
        { label: "發生時間", value: "2026-12-25 13:00 UTC" },
        { label: "確認時間", value: "2026-12-25 15:00 UTC" },
        { label: "價格", value: "49,040.0" },
      ],
      basis: [
        { label: "scope", value: "external" },
        { label: "label", value: "HH" },
      ],
      status: [],
    });
  });

  test("leaves out the label of the first swing of a scope, which has none", () => {
    const swing = { ...INTERNAL_SWING_HIGH, kind: "low" as const, label: null };

    const detail = describeOverlayItem({ kind: "swing", layer: "swings", swing }, PRECISION, SCOPE);

    expect(detail.concept).toBe("Swing Low");
    expect(detail.basis).toEqual([{ label: "scope", value: "internal" }]);
  });

  test("describes a gap with its price range, the flags it has and its current state", () => {
    const detail = describeOverlayItem({ kind: "zone", layer: "fvg", zone: ACTIVE_FVG }, PRECISION, SCOPE);

    expect(detail).toEqual({
      key: "zone:11058",
      concept: "Bearish FVG",
      rows: [
        { label: "發生時間", value: "2026-12-25 13:00 UTC" },
        { label: "確認時間", value: "2026-12-25 15:00 UTC" },
        { label: "價格區間", value: "49,000.0 – 49,020.0" },
      ],
      basis: [
        { label: "with_displacement", value: "否" },
        { label: "invalidation_price", value: "49,020.0" },
      ],
      status: [
        { label: "status", value: "active" },
        { label: "fill_ratio", value: "0%" },
      ],
      evidence: { kind: "untested" },
    });
  });

  test("lists when a zone was mitigated, filled and invalidated", () => {
    const detail = describeOverlayItem({ kind: "zone", layer: "fvg", zone: INVALIDATED_FVG }, PRECISION, SCOPE);

    expect(detail.concept).toBe("Bullish FVG");
    expect(detail.status).toEqual([
      { label: "status", value: "invalidated" },
      { label: "fill_ratio", value: "100%" },
      { label: "mitigated_at", value: "2026-12-25 13:00 UTC" },
      { label: "filled_at", value: "2026-12-25 14:00 UTC" },
      { label: "invalidated_at", value: "2026-12-25 14:00 UTC" },
    ]);
  });

  test("lists when a zone expired", () => {
    const zone = { ...ACTIVE_FVG, status: "expired", expired_at: "2026-12-25T15:00:00Z" };

    const detail = describeOverlayItem({ kind: "zone", layer: "fvg", zone }, PRECISION, SCOPE);

    expect(detail.status).toContainEqual({ label: "expired_at", value: "2026-12-25 15:00 UTC" });
  });

  test("names the zone a reversed zone came from", () => {
    const detail = describeOverlayItem({ kind: "zone", layer: "fvg", zone: INVERSE_FVG }, PRECISION, SCOPE);

    expect(detail.concept).toBe("Bearish Inverse FVG");
    expect(detail.basis).toEqual([
      { label: "origin_zone_id", value: "11056" },
      { label: "invalidation_price", value: "48,990.0" },
    ]);
  });

  test("describes an order block with the break that created it", () => {
    const detail = describeOverlayItem(
      { kind: "zone", layer: "orderBlocks", zone: ORDER_BLOCK },
      PRECISION,
      SCOPE,
    );

    expect(detail.concept).toBe("Bullish Order Block");
    expect(detail.basis).toEqual([
      { label: "with_displacement", value: "是" },
      { label: "scope", value: "external" },
      { label: "break_kind", value: "choch" },
      { label: "with_fvg", value: "否" },
      { label: "invalidation_price", value: "48,985.0" },
    ]);
    expect(detail.status).toContainEqual({ label: "mitigated_at", value: "2026-12-25 15:00 UTC" });
  });

  test("names a breaker", () => {
    const detail = describeOverlayItem({ kind: "zone", layer: "orderBlocks", zone: BREAKER }, PRECISION, SCOPE);

    expect(detail.concept).toBe("Bearish Breaker");
  });

  test("describes a liquidity level with its side, how it was found and whether it was taken", () => {
    const detail = describeOverlayItem(
      { kind: "level", layer: "liquidity", level: SWEPT_LEVEL },
      PRECISION,
      SCOPE,
    );

    expect(detail).toEqual({
      key: "level:18100",
      concept: "Sell-side Liquidity（PDL）",
      rows: [
        { label: "發生時間", value: "2026-12-24 07:00 UTC" },
        { label: "確認時間", value: "2026-12-25 00:00 UTC" },
        { label: "價格", value: "48,975.0" },
      ],
      basis: [
        { label: "kind", value: "previous_day" },
        { label: "touches", value: "1" },
      ],
      status: [
        { label: "status", value: "swept" },
        { label: "raided_at", value: "2026-12-25 14:00 UTC" },
        { label: "swept_at", value: "2026-12-25 14:00 UTC" },
      ],
    });
  });

  test("shows the scope of a swing level and the band of a level made of equal highs", () => {
    const level = { ...INTACT_LEVEL, kind: "equal", label: "EQH", lower: 49038, touches: 2 };

    const detail = describeOverlayItem({ kind: "level", layer: "liquidity", level }, PRECISION, SCOPE);

    expect(detail.concept).toBe("Buy-side Liquidity（EQH）");
    expect(detail.rows).toContainEqual({ label: "價格區間", value: "49,038.0 – 49,040.0" });
    expect(detail.basis).toEqual([
      { label: "kind", value: "equal" },
      { label: "scope", value: "internal" },
      { label: "touches", value: "2" },
    ]);
    expect(detail.status).toEqual([{ label: "status", value: "intact" }]);
  });

  test("describes the dealing range with its swings, its equilibrium and its ote", () => {
    const detail = describeOverlayItem(
      { kind: "dealingRange", layer: "premiumDiscount", range: LATEST_DEALING_RANGE },
      PRECISION,
      SCOPE,
    );

    expect(detail).toEqual({
      key: "dealing-range:2026-12-25T15:00:00Z",
      concept: "Dealing Range",
      rows: [
        { label: "確認時間", value: "2026-12-25 15:00 UTC" },
        { label: "價格區間", value: "48,980.0 – 49,040.0" },
      ],
      basis: [
        { label: "direction", value: "bullish" },
        { label: "high", value: "49,040.0（2026-12-25 13:00 UTC）" },
        { label: "low", value: "48,980.0（2026-12-25 12:00 UTC）" },
        { label: "equilibrium", value: "49,010.0" },
        { label: "ote", value: "48,992.6 – 49,002.9" },
      ],
      status: [],
    });
  });

  test("describes a trading session with its category, its hours and its high and low", () => {
    const detail = describeOverlayItem(
      { kind: "session", layer: "sessions", session: NEW_YORK_SESSION },
      PRECISION,
      SCOPE,
    );

    expect(detail).toEqual({
      key: "session:new_york:2026-12-25T11:00:00Z",
      concept: "交易時段 new_york",
      rows: [
        { label: "類別", value: "session" },
        { label: "開始時間", value: "2026-12-25 11:00 UTC" },
        { label: "結束時間", value: "2026-12-25 14:00 UTC" },
        { label: "確認時間", value: "2026-12-25 14:00 UTC" },
        { label: "High", value: "49,040.0" },
        { label: "Low", value: "48,980.0" },
      ],
      basis: [],
      status: [],
    });
  });

  test("names a kill zone and a macro window by their category", () => {
    const killzone = describeOverlayItem(
      { kind: "session", layer: "killzones", session: NEW_YORK_KILLZONE },
      PRECISION,
      SCOPE,
    );
    const macro = describeOverlayItem(
      { kind: "session", layer: "killzones", session: SILVER_BULLET },
      PRECISION,
      SCOPE,
    );

    expect(killzone.concept).toBe("Kill Zone new_york_killzone");
    expect(killzone.rows).toContainEqual({ label: "類別", value: "killzone" });
    expect(macro.concept).toBe("Macro silver_bullet_am");
    expect(macro.rows).toContainEqual({ label: "類別", value: "macro" });
  });

  test("tells two sessions of the same name on different days apart", () => {
    const nextDay = { ...NEW_YORK_SESSION, start_time: "2026-12-26T11:00:00Z" };

    const first = describeOverlayItem({ kind: "session", layer: "sessions", session: NEW_YORK_SESSION }, PRECISION, SCOPE);
    const second = describeOverlayItem({ kind: "session", layer: "sessions", session: nextDay }, PRECISION, SCOPE);

    expect(first.key).not.toBe(second.key);
  });

  test("shows prices as received when the tick size is unknown", () => {
    const detail = describeOverlayItem({ kind: "zone", layer: "fvg", zone: ACTIVE_FVG }, null, SCOPE);

    expect(detail.rows).toContainEqual({ label: "價格區間", value: "49,000 – 49,020" });
  });
});
