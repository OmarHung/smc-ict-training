import type { CalibrationBin } from "@/types/training";

/**
 * 校準曲線（Reliability Diagram）的座標換算。圖是固定的 viewBox，由 SVG 自己縮放；
 * 繪圖區是正方形，橫軸與縱軸都是 0 到 1，所以對角線就是「預測的機率 = 實際發生的比例」。
 */

const VIEW_WIDTH = 416;
const VIEW_HEIGHT = 384;
const MARGIN_TOP = 20;
const MARGIN_RIGHT = 20;
// 左邊要並排放下縱軸的名稱（直排，一個字高）與最寬的刻度「100.0%」，兩者不能疊在一起。
const MARGIN_LEFT = 76;
const PLOT_SIZE = VIEW_WIDTH - MARGIN_LEFT - MARGIN_RIGHT;

export const VIEW_BOX = { width: VIEW_WIDTH, height: VIEW_HEIGHT } as const;

/** 繪圖區的四個邊（viewBox 的座標）。 */
export const PLOT = {
  left: MARGIN_LEFT,
  right: MARGIN_LEFT + PLOT_SIZE,
  top: MARGIN_TOP,
  bottom: MARGIN_TOP + PLOT_SIZE,
} as const;

/** 兩個軸的刻度：0%、25%、50%、75%、100%。 */
export const AXIS_TICKS: readonly number[] = [0, 0.25, 0.5, 0.75, 1];

/** 標了樣本數的點之間至少要隔這麼遠（viewBox 的單位），文字才不會疊在一起。 */
const MIN_LABEL_GAP = 40;

/** 機率（0 到 1）在橫軸上的位置。 */
export function toX(probability: number): number {
  return PLOT.left + probability * PLOT_SIZE;
}

/** 比例（0 到 1）在縱軸上的位置；SVG 的 y 往下增加，所以反過來算。 */
export function toY(rate: number): number {
  return PLOT.bottom - rate * PLOT_SIZE;
}

/** 校準曲線上的一格：原本的數字，加上畫在圖上的位置。 */
export interface CurvePoint {
  /** 這一格的樣本數；報告沒有時是 null。 */
  count: number | null;
  /** 這一格預測機率的平均。 */
  meanPredicted: number;
  /** 這一格實際發生的比例。 */
  observedRate: number;
  x: number;
  y: number;
}

/**
 * 把報告裡的每一格換成圖上的點，依預測的機率由小到大排列。
 * 缺少預測或實際比例的格畫不出來，直接略過；不改動傳入的陣列。
 */
export function toCurvePoints(bins: readonly CalibrationBin[] | null): CurvePoint[] {
  return (bins ?? [])
    .flatMap(({ count, mean_predicted: meanPredicted, observed_rate: observedRate }) =>
      meanPredicted === null || observedRate === null
        ? []
        : [{ count, meanPredicted, observedRate, x: toX(meanPredicted), y: toY(observedRate) }],
    )
    .sort((first, second) => first.meanPredicted - second.meanPredicted);
}

/** `<polyline>` 的 `points`：依序連接每一格。 */
export function toPolyline(points: readonly CurvePoint[]): string {
  return points.map((point) => `${point.x},${point.y}`).join(" ");
}

/**
 * 要直接在圖上標出樣本數的點。分位數分組的格常常擠在一起，
 * 所以只標彼此隔得夠開的（由左到右），其餘的樣本數在滑鼠提示與下方的表格裡。
 */
export function pickLabelledPoints(points: readonly CurvePoint[]): CurvePoint[] {
  return points.reduce<CurvePoint[]>((labelled, point) => {
    const previous = labelled.at(-1);
    const isFarEnough = previous === undefined || point.x - previous.x >= MIN_LABEL_GAP;
    return point.count !== null && isFarEnough ? [...labelled, point] : labelled;
  }, []);
}
