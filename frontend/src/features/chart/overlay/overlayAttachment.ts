import { createSeriesMarkers, type SeriesMarker, type Time } from "lightweight-charts";

import type { ChartHandles } from "../chartHandles";
import type { ChartColors } from "../chartTheme";
import { thinMarkerTexts } from "./markerTexts";
import {
  EMPTY_OVERLAY_DRAWING,
  type OverlayDrawing,
  type OverlayMarker,
  type OverlayTone,
} from "./overlayDrawing";
import { createOverlayPrimitive } from "./overlayPrimitive";

/** 已經附加到圖表上的分析疊加。 */
export interface OverlayAttachment {
  /** 換一批要畫的圖形。 */
  setDrawing: (drawing: OverlayDrawing) => void;
  /** 把疊加從圖表上拿掉。 */
  detach: () => void;
}

/**
 * 多 / 空沿用 K 線漲 / 跌的顏色，沒有方向的標記用中性色，時段依類別各有自己的顏色。
 * Setup 不另外加色票：進場是中性色，停損是跌的顏色、停利是漲的顏色（做多做空都一樣：
 * 顏色代表的是這條線對這筆交易是虧還是賺，不是價格的方向）。
 * 顏色全部來自圖表的主題（design token），之後有其他主題時會跟著換。
 */
function resolveToneColors(colors: ChartColors): Record<OverlayTone, string> {
  return {
    bullish: colors.up,
    bearish: colors.down,
    neutral: colors.neutral,
    session: colors.session,
    killzone: colors.killzone,
    macro: colors.macro,
    entry: colors.neutral,
    stopLoss: colors.down,
    takeProfit: colors.up,
  };
}

function toSeriesMarker(
  marker: OverlayMarker,
  toneColors: Record<OverlayTone, string>,
): SeriesMarker<Time> {
  return {
    time: marker.time as Time,
    position: marker.position,
    shape: marker.shape,
    color: toneColors[marker.tone],
    text: marker.text,
    size: marker.size,
  };
}

/**
 * 把分析疊加附加到圖表的 K 線上：記號用圖表的 marker，區域與水平線畫在自己的 canvas 圖層。
 * 顏色與字型取自圖表本身的主題。縮放之後 K 線的間距會變，記號要留哪些文字得重新算。
 */
export function attachOverlay(handles: ChartHandles): OverlayAttachment {
  const { chart, candleSeries, colors } = handles;
  const toneColors = resolveToneColors(colors);
  const { fontFamily, fontSize } = chart.options().layout;
  const markers = createSeriesMarkers(candleSeries, []);
  const primitive = createOverlayPrimitive({ colors: toneColors, fontFamily, fontSize });
  candleSeries.attachPrimitive(primitive);
  const timeScale = chart.timeScale();
  let current = EMPTY_OVERLAY_DRAWING.markers;
  let drawnSpacing: number | null = null;

  const drawMarkers = () => {
    drawnSpacing = timeScale.options().barSpacing;
    const xOfTime = (time: number) => timeScale.timeToCoordinate(time as Time);
    const readable = thinMarkerTexts(current, xOfTime, fontSize);
    markers.setMarkers(readable.map((marker) => toSeriesMarker(marker, toneColors)));
  };
  const redrawAfterZoom = () => {
    if (current.length > 0 && timeScale.options().barSpacing !== drawnSpacing) {
      drawMarkers();
    }
  };
  timeScale.subscribeVisibleLogicalRangeChange(redrawAfterZoom);

  return {
    setDrawing: (drawing) => {
      current = drawing.markers;
      drawMarkers();
      primitive.setGeometry({ rects: drawing.rects, segments: drawing.segments });
    },
    detach: () => {
      // 整張圖表被移除時（卸載頁面），圖表會先被銷毀，之後才輪到這裡：已經銷毀的圖表不需要、也不能再操作。
      if (!chart.chartElement().isConnected) {
        return;
      }
      timeScale.unsubscribeVisibleLogicalRangeChange(redrawAfterZoom);
      markers.detach();
      candleSeries.detachPrimitive(primitive);
    },
  };
}
