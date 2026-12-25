import type { LogicalRange, MouseEventParams, Time } from "lightweight-charts";
import { vi, type Mock } from "vitest";

import type { ChartHandles } from "@/features/chart/chartHandles";
import type { ChartColors } from "@/features/chart/chartTheme";

/**
 * `features/chart/chartInstance` 的測試替身：測試環境沒有 canvas，不能真的建立圖表。
 * 替身記錄繪圖元件對圖表做了什麼，並且可以模擬游標移動與捲動。
 *
 * 用法：`vi.mock("./chartInstance", () => import("@/test/fakeChartInstance"))`
 */

export const FAKE_CHART_COLORS: ChartColors = {
  background: "#101113",
  text: "#8a8f98",
  grid: "#1c1e22",
  border: "#26292e",
  crosshair: "#8a8f98",
  label: "#3a3e45",
  up: "#2ebd85",
  down: "#f6465d",
  unclosed: "#f0b90b",
  neutral: "#bdbdc0",
  session: "#6f8fd8",
  killzone: "#a884d9",
  macro: "#4fb0c6",
};

type CrosshairHandler = (params: MouseEventParams<Time>) => void;
type ClickHandler = (params: MouseEventParams<Time>) => void;
type RangeHandler = (range: LogicalRange | null) => void;

/** K 線所在的 pane；成交量在下一個。 */
const PRICE_PANE_INDEX = 0;

const VISIBLE_RANGE = { from: 0, to: 100 } as LogicalRange;

export interface FakeChart {
  container: HTMLElement;
  handles: ChartHandles;
  remove: Mock;
  setCandles: Mock;
  setVolumes: Mock;
  setMarkers: Mock;
  applyCandleOptions: Mock;
  /** 目前訂閱中的 handler 數量，用來確認卸載時有取消訂閱。 */
  subscriptionCount: () => number;
  /** 模擬游標移到某一根 K 線的時間上；undefined 代表游標離開圖表。 */
  hover: (time: number | undefined) => void;
  /** 模擬捲動：畫面左邊還剩幾根 K 線；null 代表圖表還沒有可見範圍。 */
  scrollTo: (barsBefore: number | null) => void;
  /**
   * 模擬點選。替身的價格座標是 1 像素 = 1 個價格單位（`coordinateToPrice` 原樣回傳），
   * 所以 `price` 同時是被點的 y 座標。`time` 是 undefined 代表點在沒有 K 線的地方。
   */
  click: (time: number | undefined, price: number, paneIndex?: number) => void;
}

const charts: FakeChart[] = [];

/** 這個測試裡建立過的所有圖表，依建立順序。 */
export function fakeCharts(): readonly FakeChart[] {
  return charts;
}

/** 最近建立的圖表。 */
export function latestFakeChart(): FakeChart {
  const chart = charts[charts.length - 1];
  if (chart === undefined) {
    throw new Error("測試裡還沒有建立任何圖表");
  }
  return chart;
}

export function resetFakeCharts(): void {
  charts.length = 0;
}

export function createCandlestickChart(container: HTMLElement): ChartHandles {
  const crosshairHandlers = new Set<CrosshairHandler>();
  const clickHandlers = new Set<ClickHandler>();
  const rangeHandlers = new Set<RangeHandler>();
  let barsBefore = 0;
  const fake = {
    remove: vi.fn(),
    setCandles: vi.fn(),
    setVolumes: vi.fn(),
    setMarkers: vi.fn(),
    applyCandleOptions: vi.fn(),
  };
  const handles = {
    chart: {
      remove: fake.remove,
      subscribeCrosshairMove: (handler: CrosshairHandler) => crosshairHandlers.add(handler),
      unsubscribeCrosshairMove: (handler: CrosshairHandler) => crosshairHandlers.delete(handler),
      subscribeClick: (handler: ClickHandler) => clickHandlers.add(handler),
      unsubscribeClick: (handler: ClickHandler) => clickHandlers.delete(handler),
      chartElement: () => container,
      timeScale: () => ({
        subscribeVisibleLogicalRangeChange: (handler: RangeHandler) => rangeHandlers.add(handler),
        unsubscribeVisibleLogicalRangeChange: (handler: RangeHandler) =>
          rangeHandlers.delete(handler),
      }),
    },
    candleSeries: {
      setData: fake.setCandles,
      applyOptions: fake.applyCandleOptions,
      barsInLogicalRange: () => ({ barsBefore, barsAfter: 0 }),
      coordinateToPrice: (coordinate: number) => coordinate,
    },
    volumeSeries: { setData: fake.setVolumes },
    unclosedMarkers: { setMarkers: fake.setMarkers },
    colors: FAKE_CHART_COLORS,
  } as unknown as ChartHandles;

  charts.push({
    ...fake,
    container,
    handles,
    subscriptionCount: () => crosshairHandlers.size + clickHandlers.size + rangeHandlers.size,
    hover: (time) => {
      const params = { time } as MouseEventParams<Time>;
      crosshairHandlers.forEach((handler) => handler(params));
    },
    scrollTo: (remaining) => {
      barsBefore = remaining ?? 0;
      rangeHandlers.forEach((handler) => handler(remaining === null ? null : VISIBLE_RANGE));
    },
    click: (time, price, paneIndex = PRICE_PANE_INDEX) => {
      const params = { time, point: { x: 0, y: price }, paneIndex } as MouseEventParams<Time>;
      clickHandlers.forEach((handler) => handler(params));
    },
  });
  return handles;
}
