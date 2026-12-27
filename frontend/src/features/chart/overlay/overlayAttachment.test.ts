// @vitest-environment happy-dom
import { beforeEach, describe, expect, test, vi } from "vitest";

import { FAKE_CHART_COLORS } from "@/test/fakeChartInstance";

import type { ChartHandles } from "../chartHandles";
import { attachOverlay } from "./overlayAttachment";
import type { OverlayDrawing } from "./overlayDrawing";
import type { OverlayPaint } from "./overlayPainter";

const library = vi.hoisted(() => {
  const markers = { setMarkers: vi.fn(), detach: vi.fn() };
  const primitive = { setGeometry: vi.fn() };
  return {
    markers,
    primitive,
    createSeriesMarkers: vi.fn(() => markers),
    createOverlayPrimitive: vi.fn<(paint: OverlayPaint) => typeof primitive>(() => primitive),
  };
});

vi.mock("lightweight-charts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("lightweight-charts")>()),
  createSeriesMarkers: library.createSeriesMarkers,
}));

vi.mock("./overlayPrimitive", () => ({ createOverlayPrimitive: library.createOverlayPrimitive }));

const DRAWING: OverlayDrawing = {
  markers: [
    { time: 100, position: "aboveBar", shape: "square", tone: "bearish", text: "iMSS", size: 1, textPriority: 2 },
    { time: 200, position: "belowBar", shape: "arrowUp", tone: "bullish", text: "BOS", size: 1, textPriority: 2 },
    { time: 200, position: "aboveBar", shape: "circle", tone: "neutral", text: "HH", size: 0.5, textPriority: 0 },
  ],
  rects: [
    {
      fromIndex: 0,
      toIndex: 2,
      top: 49020,
      bottom: 49000,
      tone: "bearish",
      fillAlpha: 0.24,
      outline: null,
      label: "FVG",
      labelPosition: "top",
    },
  ],
  segments: [
    { fromIndex: 1, toIndex: 2, price: 49040, tone: "neutral", style: "dotted", label: "HH" },
  ],
};

function createHandles(isChartOnPage = true) {
  const element = document.createElement("div");
  if (isChartOnPage) {
    document.body.append(element);
  }
  const candleSeries = { attachPrimitive: vi.fn(), detachPrimitive: vi.fn() };
  const zoom = { barSpacing: 40, onChange: () => undefined as void };
  const unsubscribe = vi.fn();
  const timeScale = {
    options: () => ({ barSpacing: zoom.barSpacing }),
    timeToCoordinate: (time: number) => (time / 100) * zoom.barSpacing,
    subscribeVisibleLogicalRangeChange: (handler: () => void) => {
      zoom.onChange = handler;
    },
    unsubscribeVisibleLogicalRangeChange: unsubscribe,
  };
  const handles = {
    chart: {
      timeScale: () => timeScale,
      chartElement: () => element,
      options: () => ({ layout: { fontFamily: "monospace", fontSize: 12 } }),
    },
    candleSeries,
    colors: FAKE_CHART_COLORS,
  } as unknown as ChartHandles;
  return { handles, candleSeries, zoom, unsubscribe };
}

beforeEach(() => {
  vi.clearAllMocks();
  document.body.replaceChildren();
});

describe("attachOverlay", () => {
  test("adds its markers and its shapes to the candle series, starting empty", () => {
    const { handles, candleSeries } = createHandles();

    attachOverlay(handles);

    expect(library.createSeriesMarkers).toHaveBeenCalledExactlyOnceWith(candleSeries, []);
    expect(candleSeries.attachPrimitive).toHaveBeenCalledExactlyOnceWith(library.primitive);
  });

  test("paints with the colours and the font of the chart", () => {
    const { handles } = createHandles();

    attachOverlay(handles);

    expect(library.createOverlayPrimitive).toHaveBeenCalledExactlyOnceWith({
      colors: {
        bullish: FAKE_CHART_COLORS.up,
        bearish: FAKE_CHART_COLORS.down,
        neutral: FAKE_CHART_COLORS.neutral,
        session: FAKE_CHART_COLORS.session,
        killzone: FAKE_CHART_COLORS.killzone,
        macro: FAKE_CHART_COLORS.macro,
        entry: FAKE_CHART_COLORS.neutral,
        stopLoss: FAKE_CHART_COLORS.down,
        takeProfit: FAKE_CHART_COLORS.up,
      },
      fontFamily: "monospace",
      fontSize: 12,
    });
  });

  test("tells a setup's entry, stop and target apart by colour, using the colours the chart already has", () => {
    const { handles } = createHandles();

    attachOverlay(handles);

    const colors = library.createOverlayPrimitive.mock.lastCall?.[0].colors;
    const setupColors = [colors?.entry, colors?.stopLoss, colors?.takeProfit];
    expect(new Set(setupColors).size).toBe(3);
    expect(Object.values(FAKE_CHART_COLORS)).toEqual(expect.arrayContaining(setupColors));
  });

  test("turns the markers of a drawing into chart markers in the colour of their tone", () => {
    const { handles } = createHandles();

    attachOverlay(handles).setDrawing(DRAWING);

    expect(library.markers.setMarkers).toHaveBeenCalledExactlyOnceWith([
      {
        time: 100,
        position: "aboveBar",
        shape: "square",
        color: FAKE_CHART_COLORS.down,
        text: "iMSS",
        size: 1,
      },
      {
        time: 200,
        position: "belowBar",
        shape: "arrowUp",
        color: FAKE_CHART_COLORS.up,
        text: "BOS",
        size: 1,
      },
      {
        time: 200,
        position: "aboveBar",
        shape: "circle",
        color: FAKE_CHART_COLORS.neutral,
        text: "HH",
        size: 0.5,
      },
    ]);
  });

  test("drops crowded marker texts after zooming out, brings them back, and ignores plain scrolling", () => {
    const { handles, zoom } = createHandles();
    const [first, second] = DRAWING.markers;
    const markers = [first, { ...second, position: "aboveBar" as const, textPriority: 3 }];
    const texts = () => library.markers.setMarkers.mock.lastCall?.[0].map((m: { text: string }) => m.text);

    attachOverlay(handles).setDrawing({ ...DRAWING, markers });
    expect(texts()).toEqual(["iMSS", "BOS"]);
    zoom.barSpacing = 6;
    zoom.onChange();
    expect(texts()).toEqual(["", "BOS"]);
    zoom.onChange();
    expect(library.markers.setMarkers).toHaveBeenCalledTimes(2);
    zoom.barSpacing = 40;
    zoom.onChange();
    expect(texts()).toEqual(["iMSS", "BOS"]);
  });

  test("hands the zones and the levels of a drawing to the canvas layer", () => {
    const { handles } = createHandles();

    attachOverlay(handles).setDrawing(DRAWING);

    expect(library.primitive.setGeometry).toHaveBeenCalledExactlyOnceWith({
      rects: DRAWING.rects,
      segments: DRAWING.segments,
    });
  });

  test("removes its markers and its shapes from the chart when detached", () => {
    const { handles, candleSeries, unsubscribe } = createHandles();

    attachOverlay(handles).detach();

    expect(unsubscribe).toHaveBeenCalledOnce();
    expect(library.markers.detach).toHaveBeenCalledOnce();
    expect(candleSeries.detachPrimitive).toHaveBeenCalledExactlyOnceWith(library.primitive);
  });

  test("leaves a chart alone that has already been removed from the page", () => {
    const { handles, candleSeries } = createHandles(false);

    attachOverlay(handles).detach();

    expect(library.markers.detach).not.toHaveBeenCalled();
    expect(candleSeries.detachPrimitive).not.toHaveBeenCalled();
  });
});
