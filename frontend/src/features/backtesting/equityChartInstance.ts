import {
  AreaSeries,
  createChart,
  LineSeries,
  LineStyle,
  type IChartApi,
  type ISeriesApi,
} from "lightweight-charts";

import { buildChartOptions } from "@/features/chart/chartInstance";
import { readChartTheme, withAlpha } from "@/features/chart/chartTheme";

/** 回撤畫在權益下方獨立的 pane，兩者的刻度互不影響。 */
const DRAWDOWN_PANE_INDEX = 1;

/** 兩個 pane 的高度比例：權益 3、回撤 1。 */
const EQUITY_PANE_STRETCH = 3;
const DRAWDOWN_PANE_STRETCH = 1;

const EQUITY_LINE_WIDTH = 2;
const THIN_LINE_WIDTH = 1;

/** 回撤區域的填色透明度：看得出深淺，又不會蓋住格線。 */
const DRAWDOWN_FILL_ALPHA = 0.25;

/** 回撤的刻度是百分比，兩位小數。 */
const DRAWDOWN_PRICE_FORMAT = { type: "percent", precision: 2, minMove: 0.01 } as const;

/** 一張已經建立的權益曲線圖。 */
export interface EquityChartHandles {
  chart: IChartApi;
  /** 含未實現損益的權益（上方的 pane）。 */
  equitySeries: ISeriesApi<"Line">;
  /** 每一段裡最低的權益（上方的 pane，虛線）。 */
  equityLowSeries: ISeriesApi<"Line">;
  /** 回撤（下方的 pane），值是負的百分比。 */
  drawdownSeries: ISeriesApi<"Area">;
}

/**
 * 在容器裡建立圖表：上方是權益與區間最低權益，下方是回撤。
 * 顏色全部來自圖表的主題（design token）。權益線用中性色，不用代表「上漲 / 獲利」的綠色：
 * 線的顏色不替績效下結論；紅色只用在回撤。呼叫端負責在不需要時呼叫 `chart.remove()`。
 */
export function createEquityChart(container: HTMLElement): EquityChartHandles {
  const theme = readChartTheme(container);
  const { colors } = theme;
  const chart = createChart(container, buildChartOptions(theme));

  const equitySeries = chart.addSeries(LineSeries, {
    color: colors.neutral,
    lineWidth: EQUITY_LINE_WIDTH,
    priceLineVisible: false,
  });
  const equityLowSeries = chart.addSeries(LineSeries, {
    color: colors.text,
    lineWidth: THIN_LINE_WIDTH,
    lineStyle: LineStyle.Dotted,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: false,
  });
  const drawdownFill = withAlpha(colors.down, DRAWDOWN_FILL_ALPHA);
  const drawdownSeries = chart.addSeries(
    AreaSeries,
    {
      lineColor: colors.down,
      lineWidth: THIN_LINE_WIDTH,
      topColor: drawdownFill,
      bottomColor: drawdownFill,
      // 回撤是負值：填滿線的上方（線到 0 之間），而不是線的下方。
      invertFilledArea: true,
      priceFormat: DRAWDOWN_PRICE_FORMAT,
      priceLineVisible: false,
      lastValueVisible: false,
    },
    DRAWDOWN_PANE_INDEX,
  );
  const [equityPane, drawdownPane] = chart.panes();
  equityPane?.setStretchFactor(EQUITY_PANE_STRETCH);
  drawdownPane?.setStretchFactor(DRAWDOWN_PANE_STRETCH);

  return { chart, equitySeries, equityLowSeries, drawdownSeries };
}
