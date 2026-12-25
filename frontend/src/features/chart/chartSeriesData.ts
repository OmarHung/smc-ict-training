import type {
  CandlestickData,
  HistogramData,
  SeriesMarker,
  Time,
  UTCTimestamp,
} from "lightweight-charts";

import type { CandleBar } from "./candleBars";
import { withAlpha, type ChartColors } from "./chartTheme";

/** 成交量柱的透明度：看得出漲跌，但不搶走 K 線的注意力。 */
const VOLUME_ALPHA = 0.5;

/** 尚未收盤的 K 線實體的透明度：半透明的琥珀色，和實心的紅綠 K 線一眼就能區分。 */
const UNCLOSED_BODY_ALPHA = 0.35;

/** 標在尚未收盤的 K 線上方的文字。 */
export const UNCLOSED_MARKER_TEXT = "未收盤";

function toChartTime(bar: CandleBar): UTCTimestamp {
  // 圖表函式庫要求把 epoch 秒標記成 UTCTimestamp。
  return bar.time as UTCTimestamp;
}

/**
 * K 線的繪圖資料。已收盤的 K 線使用 series 的漲跌顏色；
 * 尚未收盤的那根改成琥珀色（半透明實體、琥珀色外框與影線）。
 */
export function toCandlestickData(bar: CandleBar, colors: ChartColors): CandlestickData<Time> {
  const point = {
    time: toChartTime(bar),
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
  };
  if (bar.isClosed) {
    return point;
  }
  return {
    ...point,
    color: withAlpha(colors.unclosed, UNCLOSED_BODY_ALPHA),
    borderColor: colors.unclosed,
    wickColor: colors.unclosed,
  };
}

function resolveVolumeColor(bar: CandleBar, colors: ChartColors): string {
  if (!bar.isClosed) {
    return colors.unclosed;
  }
  return bar.close >= bar.open ? colors.up : colors.down;
}

/** 成交量柱：顏色跟著那根 K 線的漲跌，尚未收盤的用琥珀色。 */
export function toVolumeData(bar: CandleBar, colors: ChartColors): HistogramData<Time> {
  return {
    time: toChartTime(bar),
    value: bar.volume,
    color: withAlpha(resolveVolumeColor(bar, colors), VOLUME_ALPHA),
  };
}

/** 尚未收盤的 K 線上方的文字標記，不單靠顏色區分。 */
export function toUnclosedMarkers(
  bars: readonly CandleBar[],
  colors: ChartColors,
): SeriesMarker<Time>[] {
  return bars
    .filter((bar) => !bar.isClosed)
    .map((bar) => ({
      time: toChartTime(bar),
      position: "aboveBar",
      shape: "arrowDown",
      color: colors.unclosed,
      text: UNCLOSED_MARKER_TEXT,
    }));
}
