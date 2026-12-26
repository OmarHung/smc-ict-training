"use client";

import { useCallback, useEffect, useState } from "react";

import type { EquitySeriesData } from "./equityChartData";
import { createEquityChart, type EquityChartHandles } from "./equityChartInstance";

type EquityChartProps = {
  /** 圖表的名稱，給輔助科技用。 */
  label: string;
  /** 三條線的資料，時間嚴格遞增（見 `toEquitySeriesData`）。內容沒變時請傳同一個物件。 */
  data: EquitySeriesData;
};

/** React 19 的 ref callback：掛上容器時建立圖表，回傳的函式在卸載時執行。 */
type AttachChart = (container: HTMLDivElement | null) => (() => void) | undefined;

/**
 * 在容器裡建立圖表並回報給 `onChange`；回傳的函式移除圖表並回報 null。
 * 沒有容器（React 清除 ref 時傳入 null）就什麼都不建立。
 */
export function mountEquityChart(
  container: HTMLDivElement | null,
  onChange: (handles: EquityChartHandles | null) => void,
): (() => void) | undefined {
  if (container === null) {
    return undefined;
  }
  const created = createEquityChart(container);
  onChange(created);
  return () => {
    created.chart.remove();
    onChange(null);
  };
}

/** 建立圖表並在卸載時移除；回傳掛在容器上的 ref 與建立好的圖表。 */
function useEquityChart(): [AttachChart, EquityChartHandles | null] {
  const [handles, setHandles] = useState<EquityChartHandles | null>(null);
  const attachChart = useCallback<AttachChart>(
    (container) => mountEquityChart(container, setHandles),
    [],
  );

  return [attachChart, handles];
}

/** 把權益、區間最低權益與回撤畫到圖表上，並讓整段曲線都在畫面裡。 */
function useEquitySeriesData(handles: EquityChartHandles | null, data: EquitySeriesData): void {
  useEffect(() => {
    if (handles === null) {
      return;
    }
    handles.equitySeries.setData(data.equity);
    handles.equityLowSeries.setData(data.equityLow);
    handles.drawdownSeries.setData(data.drawdown);
    handles.chart.timeScale().fitContent();
  }, [handles, data]);
}

/**
 * 權益曲線的繪圖元件：上方是權益與區間最低權益，下方是回撤，時間軸是 UTC。
 * 只負責把收到的資料畫出來；資料夠不夠畫、要不要畫由外層決定（見 EquityPanel）。
 * 大小跟著外層的容器。
 */
export function EquityChart({ label, data }: EquityChartProps) {
  const [attachChart, handles] = useEquityChart();
  useEquitySeriesData(handles, data);

  return (
    // chart-canvas 提供顏色，figure 與 text-small 提供座標軸的字型與字級。
    <div
      aria-label={label}
      className="chart-canvas figure size-full text-small"
      ref={attachChart}
      role="group"
    />
  );
}
