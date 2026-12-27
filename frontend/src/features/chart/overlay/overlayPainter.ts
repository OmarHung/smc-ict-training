import { withAlpha } from "../chartTheme";
import type { LabelPosition, LineStyle, OverlayTone } from "./overlayDrawing";
import { keepReadableLabels, type LabelBox } from "./overlayLabels";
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
  { align: "left" | "right"; baseline: CanvasTextBaseline; yOf: (rect: PixelRect) => number }
> = {
  above: { align: "left", baseline: "bottom", yOf: (rect) => rect.top - LABEL_PADDING_PX },
  top: { align: "left", baseline: "top", yOf: (rect) => rect.top + LABEL_PADDING_PX },
  bottom: { align: "left", baseline: "bottom", yOf: (rect) => rect.bottom - LABEL_PADDING_PX },
  topRight: { align: "right", baseline: "top", yOf: (rect) => rect.top + LABEL_PADDING_PX },
};

/** 準備好要寫、但還沒決定寫不寫的標籤。 */
interface PendingLabel {
  text: string;
  tone: OverlayTone;
  x: number;
  y: number;
  align: "left" | "right";
  baseline: CanvasTextBaseline;
  box: LabelBox;
}

function withBox(
  context: CanvasRenderingContext2D,
  label: Omit<PendingLabel, "box">,
  fontSize: number,
): PendingLabel {
  const { width } = context.measureText(label.text);
  const left = label.align === "left" ? label.x : label.x - width;
  const top = label.baseline === "top" ? label.y : label.y - fontSize;
  return { ...label, box: { left, right: left + width, top, bottom: top + fontSize } };
}

function toRectLabel(rect: PixelRect, paneWidth: number): Omit<PendingLabel, "box"> {
  const placement = LABEL_PLACEMENTS[rect.labelPosition];
  return {
    text: rect.label,
    tone: rect.tone,
    // 區域超出畫面時，標籤貼著畫面的邊緣，捲動時仍然看得到。
    x:
      placement.align === "left"
        ? Math.max(rect.left, 0) + LABEL_PADDING_PX
        : Math.min(rect.right, paneWidth) - LABEL_PADDING_PX,
    y: placement.yOf(rect),
    align: placement.align,
    baseline: placement.baseline,
  };
}

function toSegmentLabel(segment: PixelSegment): Omit<PendingLabel, "box"> {
  return {
    text: segment.label,
    tone: segment.tone,
    x: segment.right - LABEL_PADDING_PX,
    y: segment.y - LABEL_PADDING_PX,
    align: "right",
    baseline: "bottom",
  };
}

/** 重疊時先留價位線的名稱，再留顏色最明顯（還有效）的區域；一樣明顯時留比較新的。 */
function listLabels(
  { rects, segments }: OverlayLayout,
  paneWidth: number,
): Omit<PendingLabel, "box">[] {
  const labelled = rects
    .filter((rect) => rect.label !== "" && rect.right - rect.left >= MIN_LABEL_WIDTH_PX)
    .toSorted((a, b) => b.fillAlpha - a.fillAlpha || b.left - a.left);
  return [
    ...segments.filter((segment) => segment.label !== "").map(toSegmentLabel),
    ...labelled.map((rect) => toRectLabel(rect, paneWidth)),
  ];
}

function paintLabels(
  context: CanvasRenderingContext2D,
  layout: OverlayLayout,
  paint: OverlayPaint,
  paneWidth: number,
): void {
  const labels = listLabels(layout, paneWidth).map((label) => withBox(context, label, paint.fontSize));
  for (const label of keepReadableLabels(labels)) {
    context.fillStyle = withAlpha(paint.colors[label.tone], LABEL_ALPHA);
    context.textAlign = label.align;
    context.textBaseline = label.baseline;
    context.fillText(label.text, label.x, label.y);
  }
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
}

/** 把已經換算成像素的圖形畫到 canvas 上，標籤最後才寫，重疊的只留一個；畫完之後 canvas 的狀態與原本相同。 */
export function paintOverlay(
  context: CanvasRenderingContext2D,
  layout: OverlayLayout,
  paint: OverlayPaint,
  paneWidth: number,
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
  paintLabels(context, layout, paint, paneWidth);
  context.restore();
}
