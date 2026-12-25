import { CandlestickSeries, ColorType, CrosshairMode, HistogramSeries } from "lightweight-charts";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { FAKE_CHART_COLORS as COLORS } from "@/test/fakeChartInstance";

import { formatCrosshairTime, formatTickMark } from "./chartFormat";
import { buildChartOptions, createCandlestickChart } from "./chartInstance";
import type { ChartTheme } from "./chartTheme";

const THEME: ChartTheme = { colors: COLORS, fontFamily: "monospace", fontSize: 12 };

const library = vi.hoisted(() => {
  const pricePane = { setStretchFactor: vi.fn() };
  const volumePane = { setStretchFactor: vi.fn() };
  const chart = {
    addSeries: vi.fn((definition: unknown) => ({ definition })),
    panes: vi.fn(() => [pricePane, volumePane]),
  };
  return {
    chart,
    pricePane,
    volumePane,
    createChart: vi.fn(() => chart),
    createSeriesMarkers: vi.fn(() => ({ setMarkers: vi.fn() })),
  };
});

vi.mock("lightweight-charts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("lightweight-charts")>()),
  createChart: library.createChart,
  createSeriesMarkers: library.createSeriesMarkers,
}));

vi.mock("./chartTheme", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./chartTheme")>()),
  readChartTheme: () => THEME,
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("buildChartOptions", () => {
  test("labels the time axis and the crosshair in utc with its own formatters", () => {
    const options = buildChartOptions(THEME);

    expect(options.timeScale).toMatchObject({
      timeVisible: true,
      secondsVisible: false,
      tickMarkFormatter: formatTickMark,
    });
    expect(options.localization).toMatchObject({ timeFormatter: formatCrosshairTime });
  });

  test("takes every colour and the font from the theme", () => {
    const options = buildChartOptions(THEME);

    expect(options.layout).toMatchObject({
      background: { type: ColorType.Solid, color: COLORS.background },
      textColor: COLORS.text,
      fontFamily: "monospace",
      fontSize: 12,
    });
    expect(options.grid).toEqual({
      vertLines: { color: COLORS.grid },
      horzLines: { color: COLORS.grid },
    });
    expect(options.crosshair?.mode).toBe(CrosshairMode.Normal);
  });

  test("follows the size of its container", () => {
    expect(buildChartOptions(THEME).autoSize).toBe(true);
  });
});

describe("createCandlestickChart", () => {
  test("creates the chart inside the container it was given", () => {
    const container = {} as HTMLElement;

    createCandlestickChart(container);

    expect(library.createChart).toHaveBeenCalledExactlyOnceWith(container, buildChartOptions(THEME));
  });

  test("adds the candles to the first pane and the volume to a pane of its own", () => {
    const handles = createCandlestickChart({} as HTMLElement);

    const [candleCall, volumeCall] = library.chart.addSeries.mock.calls as unknown[][];
    expect(candleCall[0]).toBe(CandlestickSeries);
    expect(candleCall[1]).toMatchObject({ upColor: COLORS.up, downColor: COLORS.down });
    expect(candleCall[2]).toBeUndefined();
    expect(volumeCall[0]).toBe(HistogramSeries);
    expect(volumeCall[2]).toBe(1);
    expect(handles.candleSeries).toEqual({ definition: CandlestickSeries });
    expect(handles.volumeSeries).toEqual({ definition: HistogramSeries });
  });

  test("gives the price pane four times the height of the volume pane", () => {
    createCandlestickChart({} as HTMLElement);

    expect(library.pricePane.setStretchFactor).toHaveBeenCalledWith(4);
    expect(library.volumePane.setStretchFactor).toHaveBeenCalledWith(1);
  });

  test("attaches the unclosed markers to the candle series and exposes the colours", () => {
    const handles = createCandlestickChart({} as HTMLElement);

    expect(library.createSeriesMarkers).toHaveBeenCalledExactlyOnceWith(handles.candleSeries, []);
    expect(handles.colors).toBe(COLORS);
    expect(handles.chart).toBe(library.chart);
  });
});
