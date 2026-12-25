// @vitest-environment happy-dom
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import {
  FAKE_CHART_COLORS,
  fakeCharts,
  latestFakeChart,
  resetFakeCharts,
} from "@/test/fakeChartInstance";
import { CLOSED_CANDLES, UNCLOSED_CANDLE } from "@/test/marketFixtures";

import { toCandleBar, type CandleBar } from "./candleBars";
import { CandlestickChart, EARLIER_BARS_THRESHOLD } from "./CandlestickChart";
import { useChartHandles } from "./chartHandles";
import { toCandlestickData, toUnclosedMarkers, toVolumeData } from "./chartSeriesData";

vi.mock("./chartInstance", () => import("@/test/fakeChartInstance"));

const BARS: CandleBar[] = CLOSED_CANDLES.map(toCandleBar);
const UNCLOSED_BAR = toCandleBar(UNCLOSED_CANDLE);

type ChartOverrides = {
  bars?: readonly CandleBar[];
  tickSize?: number | null;
};

function setup(overrides: ChartOverrides = {}) {
  const onHoverBar = vi.fn();
  const onReachStart = vi.fn();
  const renderChart = ({ bars = BARS, tickSize = 0.1 }: ChartOverrides) => (
    <CandlestickChart
      bars={bars}
      label="BTC-USDT-SWAP 1H K 線"
      onHoverBar={onHoverBar}
      onReachStart={onReachStart}
      tickSize={tickSize}
    />
  );
  const view = render(renderChart(overrides));

  return {
    onHoverBar,
    onReachStart,
    unmount: view.unmount,
    update: (next: ChartOverrides) => view.rerender(renderChart(next)),
  };
}

beforeEach(() => {
  resetFakeCharts();
});

describe("CandlestickChart", () => {
  test("creates one chart inside its labelled container", () => {
    setup();

    const container = screen.getByRole("group", { name: "BTC-USDT-SWAP 1H K 線" });
    expect(fakeCharts()).toHaveLength(1);
    expect(latestFakeChart().container).toBe(container);
    expect(container.className).toContain("chart-canvas");
  });

  test("draws exactly the bars it was given, as candles and as volume", () => {
    setup();

    const chart = latestFakeChart();
    expect(chart.setCandles).toHaveBeenLastCalledWith(
      BARS.map((bar) => toCandlestickData(bar, FAKE_CHART_COLORS)),
    );
    expect(chart.setVolumes).toHaveBeenLastCalledWith(
      BARS.map((bar) => toVolumeData(bar, FAKE_CHART_COLORS)),
    );
    expect(chart.setMarkers).toHaveBeenLastCalledWith([]);
  });

  test("marks the unclosed candle when one is among the bars", () => {
    const bars = [...BARS, UNCLOSED_BAR];

    setup({ bars });

    expect(latestFakeChart().setMarkers).toHaveBeenLastCalledWith(
      toUnclosedMarkers(bars, FAKE_CHART_COLORS),
    );
    expect(latestFakeChart().setMarkers.mock.lastCall?.[0]).toHaveLength(1);
  });

  test("redraws on the same chart when earlier bars are added", () => {
    const { update } = setup({ bars: BARS.slice(1) });

    update({ bars: BARS });

    const chart = latestFakeChart();
    expect(fakeCharts()).toHaveLength(1);
    expect(chart.setCandles).toHaveBeenCalledTimes(2);
    expect(chart.setCandles.mock.lastCall?.[0]).toHaveLength(BARS.length);
  });

  test("formats the price axis by the tick size of the symbol", () => {
    setup({ tickSize: 0.01 });

    expect(latestFakeChart().applyCandleOptions).toHaveBeenCalledExactlyOnceWith({
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
  });

  test("keeps the chart's own price format when the tick size was never synced", () => {
    setup({ tickSize: null });

    expect(latestFakeChart().applyCandleOptions).not.toHaveBeenCalled();
  });

  test("reports the bar under the crosshair, and null when the cursor leaves", () => {
    const { onHoverBar } = setup();

    latestFakeChart().hover(BARS[1].time);
    latestFakeChart().hover(undefined);

    expect(onHoverBar.mock.calls).toEqual([[BARS[1]], [null]]);
  });

  test("reports null for a time that has no bar", () => {
    const { onHoverBar } = setup();

    latestFakeChart().hover(BARS[0].time - 1);

    expect(onHoverBar).toHaveBeenLastCalledWith(null);
  });

  test("says the start is near once few bars are left to the left", () => {
    const { onReachStart } = setup();

    latestFakeChart().scrollTo(EARLIER_BARS_THRESHOLD);
    expect(onReachStart).not.toHaveBeenCalled();
    latestFakeChart().scrollTo(EARLIER_BARS_THRESHOLD - 1);

    expect(onReachStart).toHaveBeenCalledOnce();
  });

  test("stays quiet while the chart has no visible range yet", () => {
    const { onReachStart } = setup();

    latestFakeChart().scrollTo(null);

    expect(onReachStart).not.toHaveBeenCalled();
  });

  test("removes the chart and its subscriptions when it goes away", () => {
    const { unmount } = setup();
    const chart = latestFakeChart();
    expect(chart.subscriptionCount()).toBe(2);

    unmount();

    expect(chart.remove).toHaveBeenCalledOnce();
    expect(chart.subscriptionCount()).toBe(0);
  });

  test("hands the chart to its children so overlays can be added without changing it", () => {
    function Overlay() {
      const handles = useChartHandles();
      return <p>{handles === null ? "沒有圖表" : "取得圖表"}</p>;
    }

    render(
      <CandlestickChart
        bars={BARS}
        label="圖表"
        onHoverBar={vi.fn()}
        onReachStart={vi.fn()}
        tickSize={null}
      >
        <Overlay />
      </CandlestickChart>,
    );

    expect(screen.getByText("取得圖表")).toBeTruthy();
  });

  test("gives no chart to a component outside of it", () => {
    function Outside() {
      return <p>{useChartHandles() === null ? "沒有圖表" : "取得圖表"}</p>;
    }

    render(<Outside />);

    expect(screen.getByText("沒有圖表")).toBeTruthy();
  });
});
