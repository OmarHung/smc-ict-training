import {
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  CrosshairMode,
  HistogramSeries,
  type ChartOptions,
  type DeepPartial,
} from "lightweight-charts";

import { formatCrosshairTime, formatTickMark } from "./chartFormat";
import type { ChartHandles } from "./chartHandles";
import { readChartTheme, type ChartTheme } from "./chartTheme";

/** 成交量畫在 K 線下方獨立的 pane，不會和之後疊在價格上的標記重疊。 */
const VOLUME_PANE_INDEX = 1;

/** 兩個 pane 的高度比例：價格 4、成交量 1。 */
const PRICE_PANE_STRETCH = 4;
const VOLUME_PANE_STRETCH = 1;

/** 最新一根 K 線右邊留白的根數，最後一根不會貼著價格軸。 */
const RIGHT_OFFSET_BARS = 4;

/** 刻度與十字線的文字自己格式化成 UTC，這裡的語系只影響數字的寫法。 */
const CHART_LOCALE = "en-US";

/**
 * 圖表的外觀設定。時間軸的刻度與十字線標籤一律是 UTC。
 * 保留 TradingView 的標誌：這是 lightweight-charts 授權要求的出處標示。
 */
export function buildChartOptions(theme: ChartTheme): DeepPartial<ChartOptions> {
  const { colors } = theme;
  const crosshairLine = { color: colors.crosshair, labelBackgroundColor: colors.label };

  return {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: colors.background },
      textColor: colors.text,
      fontFamily: theme.fontFamily,
      fontSize: theme.fontSize,
      panes: { separatorColor: colors.border },
    },
    grid: { vertLines: { color: colors.grid }, horzLines: { color: colors.grid } },
    rightPriceScale: { borderColor: colors.border },
    timeScale: {
      borderColor: colors.border,
      rightOffset: RIGHT_OFFSET_BARS,
      timeVisible: true,
      secondsVisible: false,
      tickMarkFormatter: formatTickMark,
    },
    crosshair: { mode: CrosshairMode.Normal, vertLine: crosshairLine, horzLine: crosshairLine },
    localization: { locale: CHART_LOCALE, timeFormatter: formatCrosshairTime },
  };
}

/**
 * 在容器裡建立圖表：上方是 K 線，下方是成交量。
 * 呼叫端負責在不需要時呼叫 `chart.remove()`。
 */
export function createCandlestickChart(container: HTMLElement): ChartHandles {
  const theme = readChartTheme(container);
  const { colors } = theme;
  const chart = createChart(container, buildChartOptions(theme));

  const candleSeries = chart.addSeries(CandlestickSeries, {
    upColor: colors.up,
    downColor: colors.down,
    borderUpColor: colors.up,
    borderDownColor: colors.down,
    wickUpColor: colors.up,
    wickDownColor: colors.down,
  });
  const volumeSeries = chart.addSeries(
    HistogramSeries,
    { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false },
    VOLUME_PANE_INDEX,
  );
  const [pricePane, volumePane] = chart.panes();
  pricePane?.setStretchFactor(PRICE_PANE_STRETCH);
  volumePane?.setStretchFactor(VOLUME_PANE_STRETCH);

  return {
    chart,
    candleSeries,
    volumeSeries,
    unclosedMarkers: createSeriesMarkers(candleSeries, []),
    colors,
  };
}
