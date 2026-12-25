import { withAlpha } from "../chartTheme";
import type { LabelPosition, LineStyle, OverlayTone } from "./overlayDrawing";
import type { OverlayLayout, PixelRect, PixelSegment } from "./overlayLayout";

/** 畫圖形要用的顏色與字型，來自圖表的主題。 */
export interface OverlayPaint {
  colors: Record<OverlayTone, string>;
  fontFamily: string;
  /** 標籤文字的大小（px）。 */
  fontSize: number;
}

const LINE_WIDTH_PX = 1;
/** 1px 的線畫在像素的中央才不會糊成 2px。 */
const HALF_PIXEL = 0.5;
/** 比一個像素還薄的區域也要看得到。 */
const MIN_RECT_HEIGHT_PX = 1;
/** 區域比這個寬度還窄時不畫標籤，文字會超出區域。 */
const MIN_LABEL_WIDTH_PX = 24;
const LABEL_PADDING_PX = 3;

const OUTLINE_ALPHA = 0.7;
const LINE_ALPHA = 0.8;
const LABEL_ALPHA = 0.9;

const LINE_DASHES: Record<LineStyle, number[]> = {
  solid: [],
  dashed: [4, 3],
  dotted: [1, 3],
};

/** 矩形的標籤對齊哪一條邊，以及文字的哪一側貼著那條邊。 */
const LABEL_PLACEMENTS: Record<
  LabelPosition,
  { baseline: CanvasTextBaseline; yOf: (rect: PixelRect) => number }
> = {
  above: { baseline: "bottom", yOf: (rect) => rect.top - LABEL_PADDING_PX },
  top: { baseline: "top", yOf: (rect) => rect.top + LABEL_PADDING_PX },
  bottom: { baseline: "bottom", yOf: (rect) => rect.bottom - LABEL_PADDING_PX },
};

function paintRectLabel(context: CanvasRenderingContext2D, rect: PixelRect, color: string): void {
  const placement = LABEL_PLACEMENTS[rect.labelPosition];

  context.fillStyle = withAlpha(color, LABEL_ALPHA);
  context.textAlign = "left";
  context.textBaseline = placement.baseline;
  // 區域從畫面左邊之外開始時，標籤貼著畫面的左緣，捲動時仍然看得到。
  context.fillText(rect.label, Math.max(rect.left, 0) + LABEL_PADDING_PX, placement.yOf(rect));
}

function paintRect(context: CanvasRenderingContext2D, rect: PixelRect, color: string): void {
  const width = rect.right - rect.left;
  const height = Math.max(rect.bottom - rect.top, MIN_RECT_HEIGHT_PX);

  context.fillStyle = withAlpha(color, rect.fillAlpha);
  context.fillRect(rect.left, rect.top, width, height);
  if (rect.outline !== null) {
    context.strokeStyle = withAlpha(color, OUTLINE_ALPHA);
    context.setLineDash(LINE_DASHES[rect.outline]);
    context.strokeRect(
      rect.left + HALF_PIXEL,
      rect.top + HALF_PIXEL,
      width - LINE_WIDTH_PX,
      height - LINE_WIDTH_PX,
    );
  }
  if (rect.label !== "" && width >= MIN_LABEL_WIDTH_PX) {
    paintRectLabel(context, rect, color);
  }
}

function paintSegment(
  context: CanvasRenderingContext2D,
  segment: PixelSegment,
  color: string,
): void {
  const lineY = Math.round(segment.y) + HALF_PIXEL;

  context.strokeStyle = withAlpha(color, LINE_ALPHA);
  context.setLineDash(LINE_DASHES[segment.style]);
  context.beginPath();
  context.moveTo(segment.left, lineY);
  context.lineTo(segment.right, lineY);
  context.stroke();
  if (segment.label !== "") {
    context.fillStyle = withAlpha(color, LABEL_ALPHA);
    context.textAlign = "right";
    context.textBaseline = "bottom";
    context.fillText(segment.label, segment.right - LABEL_PADDING_PX, segment.y - LABEL_PADDING_PX);
  }
}

/** 把已經換算成像素的圖形畫到 canvas 上；畫完之後 canvas 的狀態與原本相同。 */
export function paintOverlay(
  context: CanvasRenderingContext2D,
  layout: OverlayLayout,
  paint: OverlayPaint,
): void {
  context.save();
  context.font = `${paint.fontSize}px ${paint.fontFamily}`;
  context.lineWidth = LINE_WIDTH_PX;
  for (const rect of layout.rects) {
    paintRect(context, rect, paint.colors[rect.tone]);
  }
  for (const segment of layout.segments) {
    paintSegment(context, segment, paint.colors[segment.tone]);
  }
  context.restore();
}
