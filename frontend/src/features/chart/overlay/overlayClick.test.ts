import { describe, expect, test } from "vitest";

import { HIT_TOLERANCE_PX, toOverlayClick } from "./overlayClick";

const TIME = 1_798_203_600;
/** 價格座標：每個像素 2 個價格單位，y 越大價格越低。 */
const priceAt = (y: number) => 50_000 - 2 * y;

describe("toOverlayClick", () => {
  test("reads the clicked candle, the clicked price and a tolerance worth a few pixels", () => {
    const click = toOverlayClick({ time: TIME, point: { x: 40, y: 100 }, paneIndex: 0 }, priceAt);

    expect(click).toEqual({ time: TIME, price: 49_800, tolerance: 2 * HIT_TOLERANCE_PX });
  });

  test("treats a click without a pane index as a click on the price pane", () => {
    const click = toOverlayClick({ time: TIME, point: { x: 40, y: 100 } }, priceAt);

    expect(click?.price).toBe(49_800);
  });

  test.each([
    ["is not on a candle", { point: { x: 40, y: 100 } }],
    ["has no position", { time: TIME }],
    ["is on the volume pane", { time: TIME, point: { x: 40, y: 100 }, paneIndex: 1 }],
    ["uses a business day instead of a utc timestamp", { time: "2026-12-25", point: { x: 0, y: 0 } }],
  ])("ignores a click that %s", (_label, params) => {
    expect(toOverlayClick(params, priceAt)).toBeNull();
  });

  test("ignores a click whose position cannot be turned into a price", () => {
    expect(toOverlayClick({ time: TIME, point: { x: 40, y: 100 } }, () => null)).toBeNull();
  });
});
