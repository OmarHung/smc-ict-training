import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  Time,
} from "lightweight-charts";

import {
  EMPTY_OVERLAY_GEOMETRY,
  layoutOverlay,
  type OverlayGeometry,
  type OverlayScale,
} from "./overlayLayout";
import { paintOverlay, type OverlayPaint } from "./overlayPainter";

/** 附加在 K 線 series 上、畫出價格區域與水平線的 canvas 圖層。 */
export interface OverlayPrimitive extends ISeriesPrimitive<Time> {
  /** 換一批要畫的圖形，並請圖表重畫。 */
  setGeometry: (geometry: OverlayGeometry) => void;
}

const HALF = 2;

/** 圖表目前的座標換算：K 線的位置就是圖表的 logical index。 */
function readScale({ chart, series }: SeriesAttachedParameter<Time>): OverlayScale {
  const timeScale = chart.timeScale();
  return {
    visible: timeScale.getVisibleLogicalRange(),
    xOfIndex: (index) => timeScale.logicalToCoordinate(index as Logical),
    yOfPrice: (price) => series.priceToCoordinate(price),
    halfBarWidth: timeScale.options().barSpacing / HALF,
  };
}

/**
 * 建立畫分析圖形的圖層。圖形畫在 K 線的下層，不會蓋住價格本身。
 *
 * 這個物件由圖表持有並在每次重畫時呼叫，所以內部記著「目前的圖形」與「附加到哪一張圖」；
 * 這兩個狀態只在這個函式裡改變，外面拿到的圖形資料不會被修改。
 */
export function createOverlayPrimitive(paint: OverlayPaint): OverlayPrimitive {
  let geometry = EMPTY_OVERLAY_GEOMETRY;
  let attachedTo: SeriesAttachedParameter<Time> | null = null;

  const renderer: IPrimitivePaneRenderer = {
    draw: (target) => {
      if (attachedTo === null) {
        return;
      }
      const layout = layoutOverlay(geometry, readScale(attachedTo));
      target.useMediaCoordinateSpace(({ context, mediaSize }) =>
        paintOverlay(context, layout, paint, mediaSize.width),
      );
    },
  };
  const paneViews: IPrimitivePaneView[] = [{ zOrder: () => "bottom", renderer: () => renderer }];

  return {
    attached: (parameter) => {
      attachedTo = parameter;
    },
    detached: () => {
      attachedTo = null;
    },
    paneViews: () => paneViews,
    setGeometry: (next) => {
      geometry = next;
      attachedTo?.requestUpdate();
    },
  };
}
