import type { OverlayRect, OverlaySegment } from "./overlayDrawing";

/** 畫在 canvas 上的圖形：矩形與水平線段，位置以 K 線的位置與價格表示。 */
export interface OverlayGeometry {
  rects: readonly OverlayRect[];
  segments: readonly OverlaySegment[];
}

export const EMPTY_OVERLAY_GEOMETRY: OverlayGeometry = { rects: [], segments: [] };

/** 圖表目前的座標換算。 */
export interface OverlayScale {
  /** 畫面上看得到的 K 線位置範圍；圖表還沒有可見範圍時為 null。 */
  visible: { from: number; to: number } | null;
  /** 某一根 K 線中心的 x 座標。 */
  xOfIndex: (index: number) => number | null;
  yOfPrice: (price: number) => number | null;
  /** 一根 K 線所佔寬度的一半（px）。 */
  halfBarWidth: number;
}

type RectStyle = Pick<OverlayRect, "tone" | "fillAlpha" | "outline" | "label" | "labelPosition">;
type SegmentStyle = Pick<OverlaySegment, "tone" | "style" | "label">;

/** 換算成像素之後的矩形。 */
export interface PixelRect extends RectStyle {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

/** 換算成像素之後的水平線段。 */
export interface PixelSegment extends SegmentStyle {
  left: number;
  right: number;
  y: number;
}

export interface OverlayLayout {
  rects: PixelRect[];
  segments: PixelSegment[];
}

/** 畫面兩側多算一根，邊緣上只露出一半的 K 線才不會漏掉。 */
const VISIBLE_MARGIN_BARS = 1;

interface HorizontalExtent {
  left: number;
  right: number;
}

/** 從第一根的左緣到最後一根的右緣；整段都在畫面外、或圖表還算不出座標時回傳 null。 */
function layoutSpan(
  span: { fromIndex: number; toIndex: number },
  scale: OverlayScale,
): HorizontalExtent | null {
  const { visible } = scale;
  if (
    visible === null ||
    span.toIndex < visible.from - VISIBLE_MARGIN_BARS ||
    span.fromIndex > visible.to + VISIBLE_MARGIN_BARS
  ) {
    return null;
  }
  const first = scale.xOfIndex(span.fromIndex);
  const last = scale.xOfIndex(span.toIndex);
  if (first === null || last === null) {
    return null;
  }
  return { left: first - scale.halfBarWidth, right: last + scale.halfBarWidth };
}

function layoutRect(rect: OverlayRect, scale: OverlayScale): PixelRect[] {
  const extent = layoutSpan(rect, scale);
  const top = scale.yOfPrice(rect.top);
  const bottom = scale.yOfPrice(rect.bottom);
  if (extent === null || top === null || bottom === null) {
    return [];
  }
  const { tone, fillAlpha, outline, label, labelPosition } = rect;
  return [{ ...extent, top, bottom, tone, fillAlpha, outline, label, labelPosition }];
}

function layoutSegment(segment: OverlaySegment, scale: OverlayScale): PixelSegment[] {
  const extent = layoutSpan(segment, scale);
  const y = scale.yOfPrice(segment.price);
  if (extent === null || y === null) {
    return [];
  }
  const { tone, style, label } = segment;
  return [{ ...extent, y, tone, style, label }];
}

/**
 * 把圖形換算成像素座標。只留下畫面上看得到的部分：
 * 載入的 K 線很多時，圖形可能有幾千個，每次重畫只處理看得到的。
 */
export function layoutOverlay(geometry: OverlayGeometry, scale: OverlayScale): OverlayLayout {
  return {
    rects: geometry.rects.flatMap((rect) => layoutRect(rect, scale)),
    segments: geometry.segments.flatMap((segment) => layoutSegment(segment, scale)),
  };
}
