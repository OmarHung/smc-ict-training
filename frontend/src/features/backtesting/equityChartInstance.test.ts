import { AreaSeries, LineSeries, LineStyle } from "lightweight-charts";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { buildChartOptions } from "@/features/chart/chartInstance";
import type { ChartTheme } from "@/features/chart/chartTheme";
import { withAlpha } from "@/features/chart/chartTheme";
import { FAKE_CHART_COLORS as COLORS } from "@/test/fakeChartInstance";

import { createEquityChart } from "./equityChartInstance";

const THEME: ChartTheme = { colors: COLORS, fontFamily: "monospace", fontSize: 12 };

type Pane = { setStretchFactor: (factor: number) => void };

const library = vi.hoisted(() => {
  const equityPane = { setStretchFactor: vi.fn() };
  const drawdownPane = { setStretchFactor: vi.fn() };
  const chart = {
    addSeries: vi.fn((definition: unknown, options: unknown) => ({ definition, options })),
    panes: vi.fn((): Pane[] => [equityPane, drawdownPane]),
  };
  return { chart, equityPane, drawdownPane, createChart: vi.fn(() => chart) };
});

vi.mock("lightweight-charts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("lightweight-charts")>()),
  createChart: library.createChart,
}));

vi.mock("@/features/chart/chartTheme", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/features/chart/chartTheme")>()),
  readChartTheme: () => THEME,
}));

/** 第幾次 `addSeries` 收到的三個參數：系列的種類、設定與 pane。 */
function seriesCall(index: number): unknown[] {
  const call = (library.chart.addSeries.mock.calls as unknown[][])[index];
  if (call === undefined) {
    throw new Error(`圖表沒有建立第 ${index + 1} 個系列`);
  }
  return call;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("createEquityChart", () => {
  test("creates the chart inside the container with the options every chart shares", () => {
    const container = {} as HTMLElement;

    createEquityChart(container);

    expect(library.createChart).toHaveBeenCalledExactlyOnceWith(container, buildChartOptions(THEME));
  });

  test("draws the equity and the lowest equity as lines in the first pane", () => {
    createEquityChart({} as HTMLElement);

    const [equityCall, lowCall] = [seriesCall(0), seriesCall(1)];
    expect(equityCall[0]).toBe(LineSeries);
    expect(equityCall[2]).toBeUndefined();
    expect(lowCall[0]).toBe(LineSeries);
    expect(lowCall[2]).toBeUndefined();
    expect(lowCall[1]).toMatchObject({ lineStyle: LineStyle.Dotted, lastValueVisible: false });
  });

  test("draws the equity in a neutral colour, never in the colour that means a gain", () => {
    createEquityChart({} as HTMLElement);

    expect(seriesCall(0)[1]).toMatchObject({ color: COLORS.neutral });
    expect(seriesCall(1)[1]).toMatchObject({ color: COLORS.text });
    expect(JSON.stringify(library.chart.addSeries.mock.calls)).not.toContain(COLORS.up);
  });

  test("draws the drawdown as a red area in a pane of its own, in percent", () => {
    createEquityChart({} as HTMLElement);

    const [definition, options, paneIndex] = seriesCall(2);
    expect(definition).toBe(AreaSeries);
    expect(paneIndex).toBe(1);
    expect(options).toMatchObject({
      lineColor: COLORS.down,
      priceFormat: { type: "percent", precision: 2, minMove: 0.01 },
      lastValueVisible: false,
    });
  });

  test("fills the drawdown between the line and zero with a translucent colour", () => {
    createEquityChart({} as HTMLElement);

    const fill = withAlpha(COLORS.down, 0.25);
    expect(seriesCall(2)[1]).toMatchObject({
      invertFilledArea: true,
      topColor: fill,
      bottomColor: fill,
    });
    expect(fill).not.toBe(COLORS.down);
  });

  test("gives the equity three times the height of the drawdown", () => {
    createEquityChart({} as HTMLElement);

    expect(library.equityPane.setStretchFactor).toHaveBeenCalledExactlyOnceWith(3);
    expect(library.drawdownPane.setStretchFactor).toHaveBeenCalledExactlyOnceWith(1);
  });

  test("still returns the chart when the library reports no panes", () => {
    library.chart.panes.mockReturnValueOnce([]);

    const handles = createEquityChart({} as HTMLElement);

    expect(handles.chart).toBe(library.chart);
    expect(library.equityPane.setStretchFactor).not.toHaveBeenCalled();
  });

  test("hands back the chart and the three series it created", () => {
    const handles = createEquityChart({} as HTMLElement);

    const results = library.chart.addSeries.mock.results.map((result) => result.value as unknown);
    expect(handles.chart).toBe(library.chart);
    expect(handles.equitySeries).toBe(results[0]);
    expect(handles.equityLowSeries).toBe(results[1]);
    expect(handles.drawdownSeries).toBe(results[2]);
  });
});
