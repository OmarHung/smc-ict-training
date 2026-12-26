import { vi, type Mock } from "vitest";

import type { EquityChartHandles } from "@/features/backtesting/equityChartInstance";

/**
 * `features/backtesting/equityChartInstance` 的測試替身：測試環境沒有 canvas，不能真的建立圖表。
 * 替身記錄繪圖元件把什麼資料交給三條線，以及圖表有沒有被移除。
 *
 * 用法：`vi.mock("./equityChartInstance", () => import("@/test/fakeEquityChart"))`
 */

export interface FakeEquityChart {
  container: HTMLElement;
  handles: EquityChartHandles;
  remove: Mock;
  setEquity: Mock;
  setEquityLow: Mock;
  setDrawdown: Mock;
  fitContent: Mock;
}

const charts: FakeEquityChart[] = [];

/** 這個測試裡建立過的所有權益曲線圖，依建立順序。 */
export function fakeEquityCharts(): readonly FakeEquityChart[] {
  return charts;
}

/** 最近建立的權益曲線圖。 */
export function latestFakeEquityChart(): FakeEquityChart {
  const chart = charts[charts.length - 1];
  if (chart === undefined) {
    throw new Error("測試裡還沒有建立任何權益曲線圖");
  }
  return chart;
}

export function resetFakeEquityCharts(): void {
  charts.length = 0;
}

export function createEquityChart(container: HTMLElement): EquityChartHandles {
  const fake = {
    remove: vi.fn(),
    setEquity: vi.fn(),
    setEquityLow: vi.fn(),
    setDrawdown: vi.fn(),
    fitContent: vi.fn(),
  };
  const handles = {
    chart: { remove: fake.remove, timeScale: () => ({ fitContent: fake.fitContent }) },
    equitySeries: { setData: fake.setEquity },
    equityLowSeries: { setData: fake.setEquityLow },
    drawdownSeries: { setData: fake.setDrawdown },
  } as unknown as EquityChartHandles;

  charts.push({ ...fake, container, handles });
  return handles;
}
