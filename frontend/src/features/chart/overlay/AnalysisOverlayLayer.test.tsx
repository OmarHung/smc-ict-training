// @vitest-environment happy-dom
import { act, render } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { latestFakeChart, resetFakeCharts } from "@/test/fakeChartInstance";
import { fakeOverlays, latestFakeOverlay, resetFakeOverlays } from "@/test/fakeOverlayAttachment";
import { CLOSED_CANDLES } from "@/test/marketFixtures";

import { toCandleBar, type CandleBar } from "../candleBars";
import { CandlestickChart } from "../CandlestickChart";
import { AnalysisOverlayLayer } from "./AnalysisOverlayLayer";
import { HIT_TOLERANCE_PX } from "./overlayClick";
import { EMPTY_OVERLAY_DRAWING, type OverlayDrawing } from "./overlayDrawing";

vi.mock("../chartInstance", () => import("@/test/fakeChartInstance"));
vi.mock("./overlayAttachment", () => import("@/test/fakeOverlayAttachment"));

const BARS: CandleBar[] = CLOSED_CANDLES.map(toCandleBar);

const DRAWING: OverlayDrawing = {
  markers: [
    { time: BARS[1].time, position: "aboveBar", shape: "square", tone: "bearish", text: "iMSS", size: 1, textPriority: 1 },
  ],
  rects: [],
  segments: [],
};

function setup(initial: OverlayDrawing = DRAWING) {
  const onPick = vi.fn();
  const noop = vi.fn();
  const renderChart = (drawing: OverlayDrawing) => (
    <CandlestickChart bars={BARS} label="K 線" onHoverBar={noop} onReachStart={noop} tickSize={0.1}>
      <AnalysisOverlayLayer drawing={drawing} onPick={onPick} />
    </CandlestickChart>
  );
  const view = render(renderChart(initial));

  return {
    onPick,
    unmount: view.unmount,
    update: (drawing: OverlayDrawing) => view.rerender(renderChart(drawing)),
  };
}

beforeEach(() => {
  resetFakeCharts();
  resetFakeOverlays();
});

describe("AnalysisOverlayLayer", () => {
  test("attaches itself to the chart it is placed in and draws what it is given", () => {
    setup();

    expect(fakeOverlays()).toHaveLength(1);
    expect(latestFakeOverlay().handles).toBe(latestFakeChart().handles);
    expect(latestFakeOverlay().setDrawing).toHaveBeenLastCalledWith(DRAWING);
  });

  test("redraws on the same attachment when the drawing changes", () => {
    const { update } = setup();

    update(EMPTY_OVERLAY_DRAWING);

    expect(fakeOverlays()).toHaveLength(1);
    expect(latestFakeOverlay().setDrawing).toHaveBeenLastCalledWith(EMPTY_OVERLAY_DRAWING);
    expect(latestFakeOverlay().detach).not.toHaveBeenCalled();
  });

  test("does not redraw when it is rendered again with the same drawing", () => {
    const { update } = setup();

    update(DRAWING);

    expect(latestFakeOverlay().setDrawing).toHaveBeenCalledOnce();
  });

  test("reports the candle and the price that were clicked, with a tolerance of a few pixels", () => {
    const { onPick } = setup();

    act(() => latestFakeChart().click(BARS[1].time, 49010));

    expect(onPick).toHaveBeenCalledExactlyOnceWith({
      time: BARS[1].time,
      price: 49010,
      tolerance: HIT_TOLERANCE_PX,
    });
  });

  test.each([
    ["outside the candles", undefined, 0],
    ["on the volume pane", BARS[1].time, 1],
  ])("ignores a click %s", (_label, time, paneIndex) => {
    const { onPick } = setup();

    act(() => latestFakeChart().click(time, 49010, paneIndex));

    expect(onPick).not.toHaveBeenCalled();
  });

  test("takes itself off the chart and stops listening for clicks when it is removed", () => {
    const { unmount } = setup();
    const chart = latestFakeChart();
    const overlay = latestFakeOverlay();

    unmount();

    expect(overlay.detach).toHaveBeenCalledOnce();
    expect(chart.subscriptionCount()).toBe(0);
  });
});
