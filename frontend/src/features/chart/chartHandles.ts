import { createContext, useContext } from "react";
import type { IChartApi, ISeriesApi, ISeriesMarkersPluginApi, Time } from "lightweight-charts";

import type { ChartColors } from "./chartTheme";

/** 一張已經建立的圖表：繪圖元件與疊加層透過它操作 lightweight-charts。 */
export interface ChartHandles {
  chart: IChartApi;
  /** K 線（第一個 pane）。價格相關的疊加層附加在這個 series 上。 */
  candleSeries: ISeriesApi<"Candlestick">;
  /** 成交量（第二個 pane）。 */
  volumeSeries: ISeriesApi<"Histogram">;
  /** 「未收盤」的文字標記。 */
  unclosedMarkers: ISeriesMarkersPluginApi<Time>;
  colors: ChartColors;
}

/**
 * 把圖表交給 `CandlestickChart` 的 children。
 *
 * 擴充點：之後的疊加層（swing、FVG、Order Block 等結構標記與價格區域）寫成
 * `CandlestickChart` 的 children，用 `useChartHandles()` 取得 chart 與 candleSeries，
 * 在自己的 effect 裡 attach / detach primitive 或 marker。繪圖元件本身不需要修改。
 */
export const ChartHandlesContext = createContext<ChartHandles | null>(null);

/** 取得所在的圖表；圖表還沒建立（或不在 `CandlestickChart` 裡）時為 null。 */
export function useChartHandles(): ChartHandles | null {
  return useContext(ChartHandlesContext);
}
