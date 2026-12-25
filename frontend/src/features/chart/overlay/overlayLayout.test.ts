import { describe, expect, test } from "vitest";

import type { OverlayRect, OverlaySegment } from "./overlayDrawing";
import { layoutOverlay, type OverlayScale } from "./overlayLayout";

const RECT: OverlayRect = {
  fromIndex: 0,
  toIndex: 2,
  top: 49020,
  bottom: 49000,
  tone: "bearish",
  fillAlpha: 0.24,
  outline: "dashed",
  label: "IFVG",
  labelPosition: "top",
};

const SEGMENT: OverlaySegment = {
  fromIndex: 1,
  toIndex: 2,
  price: 49040,
  tone: "neutral",
  style: "dotted",
  label: "HH",
};

/** 每根 K 線寬 10px，第 0 根的中心在 x = 100；價格 50000 在 y = 0，每個價格單位 1px。 */
function scale(overrides: Partial<OverlayScale> = {}): OverlayScale {
  return {
    visible: { from: 0, to: 2 },
    xOfIndex: (index) => 100 + 10 * index,
    yOfPrice: (price) => 50000 - price,
    halfBarWidth: 4,
    ...overrides,
  };
}

describe("layoutOverlay", () => {
  test("stretches a rectangle from the left edge of its first bar to the right edge of its last", () => {
    const { rects } = layoutOverlay({ rects: [RECT], segments: [] }, scale());

    expect(rects).toEqual([
      {
        left: 96,
        right: 124,
        top: 980,
        bottom: 1000,
        tone: "bearish",
        fillAlpha: 0.24,
        outline: "dashed",
        label: "IFVG",
        labelPosition: "top",
      },
    ]);
  });

  test("keeps where the label of a rectangle goes", () => {
    const { rects } = layoutOverlay(
      { rects: [{ ...RECT, labelPosition: "above" }], segments: [] },
      scale(),
    );

    expect(rects).toEqual([expect.objectContaining({ label: "IFVG", labelPosition: "above" })]);
  });

  test("places a segment at its price across the bars it spans", () => {
    const { segments } = layoutOverlay({ rects: [], segments: [SEGMENT] }, scale());

    expect(segments).toEqual([
      { left: 106, right: 124, y: 960, tone: "neutral", style: "dotted", label: "HH" },
    ]);
  });

  test.each([
    ["ends before the visible bars", { from: 10, to: 20 }],
    ["starts after the visible bars", { from: -20, to: -10 }],
  ])("skips a shape that %s", (_label, visible) => {
    const layout = layoutOverlay({ rects: [RECT], segments: [SEGMENT] }, scale({ visible }));

    expect(layout).toEqual({ rects: [], segments: [] });
  });

  test("keeps a shape that is only partly on screen", () => {
    const layout = layoutOverlay(
      { rects: [RECT], segments: [SEGMENT] },
      scale({ visible: { from: 1.6, to: 40 } }),
    );

    expect(layout.rects).toHaveLength(1);
    expect(layout.segments).toHaveLength(1);
  });

  test("lays out nothing while the chart has no visible range", () => {
    const layout = layoutOverlay({ rects: [RECT], segments: [SEGMENT] }, scale({ visible: null }));

    expect(layout).toEqual({ rects: [], segments: [] });
  });

  test.each([
    ["a time", { xOfIndex: () => null }],
    ["a price", { yOfPrice: () => null }],
  ])("skips a shape when the chart cannot place %s", (_label, overrides) => {
    const layout = layoutOverlay({ rects: [RECT], segments: [SEGMENT] }, scale(overrides));

    expect(layout).toEqual({ rects: [], segments: [] });
  });
});
