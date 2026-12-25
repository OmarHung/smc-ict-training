"use client";

import { memo, useCallback, useEffect, useState, type ReactNode } from "react";
import type { LogicalRange, MouseEventParams, Time } from "lightweight-charts";

import type { CandleBar } from "./candleBars";
import { toPriceFormat } from "./chartFormat";
import { ChartHandlesContext, type ChartHandles } from "./chartHandles";
import { createCandlestickChart } from "./chartInstance";
import { toCandlestickData, toUnclosedMarkers, toVolumeData } from "./chartSeriesData";

/** 畫面左邊剩下不到這個數量的 K 線時，通知外層載入更早的資料。 */
export const EARLIER_BARS_THRESHOLD = 50;

type CandlestickChartProps = {
  /** 圖表的名稱，給輔助科技用。 */
  label: string;
  /** 由舊到新、開盤時間不重複的 K 線。 */
  bars: readonly CandleBar[];
  /** 價格的最小跳動單位；合約規格還沒同步時為 null，沿用圖表內建的價格格式。 */
  tickSize: number | null;
  /** 游標移到某一根 K 線上時通知；游標離開圖表時為 null。 */
  onHoverBar: (bar: CandleBar | null) => void;
  /** 畫面捲到接近最舊的一根 K 線時通知。要不要、能不能載入由外層決定。 */
  onReachStart: () => void;
  /** 疊加層：在圖表建立之後透過 `useChartHandles()` 取得圖表（見 chartHandles.ts）。 */
  children?: ReactNode;
};

/** React 19 的 ref callback：掛上容器時建立圖表，回傳的函式在卸載時執行。 */
type AttachChart = (container: HTMLDivElement | null) => (() => void) | undefined;

/** 建立圖表並在卸載時移除；回傳掛在容器上的 ref 與建立好的圖表。 */
function useChart(): [AttachChart, ChartHandles | null] {
  const [handles, setHandles] = useState<ChartHandles | null>(null);

  const attachChart = useCallback<AttachChart>((container) => {
    if (container === null) {
      return undefined;
    }
    const created = createCandlestickChart(container);
    setHandles(created);
    return () => {
      created.chart.remove();
      setHandles(null);
    };
  }, []);

  return [attachChart, handles];
}

/** 把 K 線、成交量與「未收盤」標記畫到圖表上。 */
function useSeriesData(handles: ChartHandles | null, bars: readonly CandleBar[]): void {
  useEffect(() => {
    if (handles === null) {
      return;
    }
    const { candleSeries, volumeSeries, unclosedMarkers, colors } = handles;
    candleSeries.setData(bars.map((bar) => toCandlestickData(bar, colors)));
    volumeSeries.setData(bars.map((bar) => toVolumeData(bar, colors)));
    unclosedMarkers.setMarkers(toUnclosedMarkers(bars, colors));
  }, [handles, bars]);
}

/** 價格軸的小數位數跟著標的的 tick size。 */
function usePriceFormat(handles: ChartHandles | null, tickSize: number | null): void {
  useEffect(() => {
    const priceFormat = toPriceFormat(tickSize);
    if (handles !== null && priceFormat !== null) {
      handles.candleSeries.applyOptions({ priceFormat });
    }
  }, [handles, tickSize]);
}

/** 游標所在的 K 線：用十字線的時間找回原本的那一根。 */
function useHoveredBar(
  handles: ChartHandles | null,
  bars: readonly CandleBar[],
  onHoverBar: (bar: CandleBar | null) => void,
): void {
  useEffect(() => {
    if (handles === null) {
      return;
    }
    const { chart } = handles;
    const barsByTime = new Map(bars.map((bar) => [bar.time, bar]));
    const handleCrosshairMove = ({ time }: MouseEventParams<Time>) => {
      onHoverBar(typeof time === "number" ? (barsByTime.get(time) ?? null) : null);
    };
    chart.subscribeCrosshairMove(handleCrosshairMove);
    return () => chart.unsubscribeCrosshairMove(handleCrosshairMove);
  }, [handles, bars, onHoverBar]);
}

/** 往左捲動到接近最舊的一根 K 線時通知外層。 */
function useReachStart(handles: ChartHandles | null, onReachStart: () => void): void {
  useEffect(() => {
    if (handles === null) {
      return;
    }
    const { chart, candleSeries } = handles;
    const timeScale = chart.timeScale();
    const handleRangeChange = (range: LogicalRange | null) => {
      const barsInfo = range === null ? null : candleSeries.barsInLogicalRange(range);
      if (barsInfo !== null && barsInfo.barsBefore < EARLIER_BARS_THRESHOLD) {
        onReachStart();
      }
    };
    timeScale.subscribeVisibleLogicalRangeChange(handleRangeChange);
    return () => timeScale.unsubscribeVisibleLogicalRangeChange(handleRangeChange);
  }, [handles, onReachStart]);
}

/**
 * K 線圖的繪圖元件：K 線加成交量，時間軸是 UTC。
 *
 * 只負責把收到的 K 線畫出來，以及回報游標與捲動的位置；
 * 資料從哪裡來、什麼時候載入更多，都由外層決定（見 useCandleHistory）。
 * 這個元件沒有任何疊加功能，之後的疊加層以 children 的形式加入。
 */
export const CandlestickChart = memo(function CandlestickChart({
  label,
  bars,
  tickSize,
  onHoverBar,
  onReachStart,
  children,
}: CandlestickChartProps) {
  const [attachChart, handles] = useChart();
  useSeriesData(handles, bars);
  usePriceFormat(handles, tickSize);
  useHoveredBar(handles, bars, onHoverBar);
  useReachStart(handles, onReachStart);

  return (
    <ChartHandlesContext value={handles}>
      {/* chart-canvas 提供顏色，figure 與 text-small 提供座標軸的字型與字級。 */}
      <div
        aria-label={label}
        className="chart-canvas figure size-full text-small"
        ref={attachChart}
        role="group"
      />
      {children}
    </ChartHandlesContext>
  );
});
