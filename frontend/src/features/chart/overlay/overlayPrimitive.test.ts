import type { IPrimitivePaneRenderer, SeriesAttachedParameter, Time } from "lightweight-charts";
import { describe, expect, test, vi } from "vitest";

import type { OverlayRect } from "./overlayDrawing";
import type { OverlayPaint } from "./overlayPainter";
import { createOverlayPrimitive } from "./overlayPrimitive";

type DrawTarget = Parameters<IPrimitivePaneRenderer["draw"]>[0];

const PAINT: OverlayPaint = {
  colors: {
    bullish: "#2ebd85",
    bearish: "#f6465d",
    neutral: "#bdbdc0",
    session: "#6f8fd8",
    killzone: "#a884d9",
    macro: "#4fb0c6",
    entry: "#bdbdc0",
    stopLoss: "#f6465d",
    takeProfit: "#2ebd85",
  },
  fontFamily: "monospace",
  fontSize: 12,
};

const RECT: OverlayRect = {
  fromIndex: 0,
  toIndex: 2,
  top: 49020,
  bottom: 49000,
  tone: "bearish",
  fillAlpha: 0.24,
  outline: null,
  label: "",
  labelPosition: "top",
};

/** 每根 K 線寬 10px（第 0 根的中心在 x = 100），價格 50000 在 y = 0。 */
function createChart() {
  const requestUpdate = vi.fn();
  const attachedTo = {
    chart: {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 2 }),
        logicalToCoordinate: (index: number) => 100 + 10 * index,
        options: () => ({ barSpacing: 10 }),
      }),
    },
    series: { priceToCoordinate: (price: number) => 50000 - price },
    requestUpdate,
  } as unknown as SeriesAttachedParameter<Time>;
  return { attachedTo, requestUpdate };
}

function createTarget() {
  const context = {
    save: vi.fn(),
    restore: vi.fn(),
    fillRect: vi.fn(),
    setLineDash: vi.fn(),
    measureText: () => ({ width: 20 }),
  };
  const target = {
    useMediaCoordinateSpace: (
      draw: (scope: { context: unknown; mediaSize: { width: number } }) => void,
    ) => draw({ context, mediaSize: { width: 400 } }),
  } as unknown as DrawTarget;
  return { context, target };
}

function drawOnto(primitive: ReturnType<typeof createOverlayPrimitive>) {
  const { context, target } = createTarget();
  const [view] = primitive.paneViews?.() ?? [];
  view.renderer()?.draw(target);
  return context;
}

describe("createOverlayPrimitive", () => {
  test("draws beneath the candles so the analysis never hides the price", () => {
    const primitive = createOverlayPrimitive(PAINT);

    const views = primitive.paneViews?.() ?? [];

    expect(views).toHaveLength(1);
    expect(views[0].zOrder?.()).toBe("bottom");
  });

  test("draws its shapes at the coordinates the chart gives for their bars and prices", () => {
    const primitive = createOverlayPrimitive(PAINT);
    const { attachedTo } = createChart();
    primitive.attached?.(attachedTo);
    primitive.setGeometry({ rects: [RECT], segments: [] });

    const context = drawOnto(primitive);

    expect(context.fillRect).toHaveBeenCalledExactlyOnceWith(95, 980, 30, 20);
  });

  test("asks the chart to redraw when its shapes change", () => {
    const primitive = createOverlayPrimitive(PAINT);
    const { attachedTo, requestUpdate } = createChart();
    primitive.attached?.(attachedTo);

    primitive.setGeometry({ rects: [RECT], segments: [] });

    expect(requestUpdate).toHaveBeenCalledOnce();
  });

  test("draws nothing before it is attached to a chart", () => {
    const primitive = createOverlayPrimitive(PAINT);
    primitive.setGeometry({ rects: [RECT], segments: [] });

    const context = drawOnto(primitive);

    expect(context.fillRect).not.toHaveBeenCalled();
  });

  test("stops drawing and stops asking for redraws once it is detached", () => {
    const primitive = createOverlayPrimitive(PAINT);
    const { attachedTo, requestUpdate } = createChart();
    primitive.attached?.(attachedTo);
    primitive.detached?.();

    primitive.setGeometry({ rects: [RECT], segments: [] });
    const context = drawOnto(primitive);

    expect(requestUpdate).not.toHaveBeenCalled();
    expect(context.fillRect).not.toHaveBeenCalled();
  });
});
