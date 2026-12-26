import {
  AXIS_TICKS,
  pickLabelledPoints,
  PLOT,
  toPolyline,
  toX,
  toY,
  VIEW_BOX,
  type CurvePoint,
} from "./calibrationGeometry";
import { formatProbability } from "./trainingFormat";

/** 圖上的一條曲線：校準前，或校準後（模型最後輸出的機率）。 */
export interface CurveSeries {
  id: "uncalibrated" | "calibrated";
  label: string;
  points: readonly CurvePoint[];
}

/**
 * 兩條曲線都只用中性色，靠亮度與標記的形狀（實心 / 空心）區分，圖例另外用文字說明；
 * 平台的綠、紅只保留給語意狀態，accent 只用來標示選取，所以這裡都不使用。
 */
const SERIES_STYLE: Readonly<Record<CurveSeries["id"], { line: string; marker: string }>> = {
  calibrated: { line: "stroke-ink", marker: "fill-ink stroke-surface" },
  uncalibrated: { line: "stroke-secondary", marker: "fill-surface stroke-secondary" },
};

const LINE_WIDTH = 2;
const MARKER_RADIUS = 4;
const MARKER_RING_WIDTH = 2;
/** 滑鼠提示的感應範圍比標記本身大，小點才指得到。 */
const HIT_RADIUS = 12;
const REFERENCE_LINE_WIDTH = 1.5;
const REFERENCE_DASH = "6 4";
const TICK_LABEL_GAP = 16;
const AXIS_TITLE_GAP = 38;
const Y_TICK_LABEL_GAP = 8;
const Y_AXIS_TITLE_X = 14;
const COUNT_LABEL_GAP = 10;
const COUNT_LABEL_BELOW_GAP = 18;
const LEGEND_SWATCH = { width: 28, height: 12 } as const;

const PLOT_CENTER_X = (PLOT.left + PLOT.right) / 2;
const PLOT_CENTER_Y = (PLOT.top + PLOT.bottom) / 2;

function describePoint(label: string, point: CurvePoint): string {
  const count = point.count === null ? "樣本數不明" : `${point.count} 筆`;
  return `${label}：平均預測 ${formatProbability(point.meanPredicted)}，實際 ${formatProbability(point.observedRate)}，${count}`;
}

/** 格線、刻度與兩個軸的名稱。 */
function Axes() {
  return (
    <g>
      {AXIS_TICKS.map((tick) => (
        <g key={tick}>
          <line className="stroke-border" x1={toX(tick)} x2={toX(tick)} y1={PLOT.top} y2={PLOT.bottom} />
          <line className="stroke-border" x1={PLOT.left} x2={PLOT.right} y1={toY(tick)} y2={toY(tick)} />
          <text
            className="figure fill-muted text-small"
            textAnchor="middle"
            x={toX(tick)}
            y={PLOT.bottom + TICK_LABEL_GAP}
          >
            {formatProbability(tick)}
          </text>
          <text
            className="figure fill-muted text-small"
            dominantBaseline="middle"
            textAnchor="end"
            x={PLOT.left - Y_TICK_LABEL_GAP}
            y={toY(tick)}
          >
            {formatProbability(tick)}
          </text>
        </g>
      ))}
      <text
        className="fill-secondary text-small"
        textAnchor="middle"
        x={PLOT_CENTER_X}
        y={PLOT.bottom + AXIS_TITLE_GAP}
      >
        預測的停利機率（每格的平均）
      </text>
      <text
        className="fill-secondary text-small"
        textAnchor="middle"
        transform={`rotate(-90 ${Y_AXIS_TITLE_X} ${PLOT_CENTER_Y})`}
        x={Y_AXIS_TITLE_X}
        y={PLOT_CENTER_Y}
      >
        實際停利的比例
      </text>
    </g>
  );
}

/** 對角線：預測的機率等於實際發生的比例，也就是完全校準。 */
function ReferenceLine() {
  return (
    <line
      className="stroke-muted"
      strokeDasharray={REFERENCE_DASH}
      strokeWidth={REFERENCE_LINE_WIDTH}
      x1={toX(0)}
      x2={toX(1)}
      y1={toY(0)}
      y2={toY(1)}
    />
  );
}

/** 一條曲線：連線，加上每一格的標記與滑鼠提示。 */
function SeriesMarks({ series }: { series: CurveSeries }) {
  const style = SERIES_STYLE[series.id];

  return (
    <g>
      {series.points.length > 1 && (
        <polyline
          className={style.line}
          fill="none"
          points={toPolyline(series.points)}
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={LINE_WIDTH}
        />
      )}
      {series.points.map((point) => (
        <g key={`${point.meanPredicted}:${point.observedRate}`}>
          <circle
            className={style.marker}
            cx={point.x}
            cy={point.y}
            r={MARKER_RADIUS}
            strokeWidth={MARKER_RING_WIDTH}
          />
          <circle cx={point.x} cy={point.y} fill="transparent" r={HIT_RADIUS}>
            <title>{describePoint(series.label, point)}</title>
          </circle>
        </g>
      ))}
    </g>
  );
}

/** 直接標在圖上的樣本數；太靠近上緣時改標在點的下方。 */
function CountLabels({ points }: { points: readonly CurvePoint[] }) {
  return (
    <g>
      {pickLabelledPoints(points).map((point) => {
        const isNearTop = point.y - COUNT_LABEL_GAP < PLOT.top + COUNT_LABEL_GAP;
        const y = isNearTop ? point.y + COUNT_LABEL_BELOW_GAP : point.y - COUNT_LABEL_GAP;
        return (
          <text
            className="figure fill-muted text-small"
            key={`${point.meanPredicted}:${point.observedRate}`}
            textAnchor="middle"
            x={point.x}
            y={y}
          >
            n={point.count}
          </text>
        );
      })}
    </g>
  );
}

type SwatchProps = {
  line: string;
  marker?: string;
  isDashed?: boolean;
};

/** 圖例裡的樣本：和圖上一樣的線與標記。 */
function Swatch({ line, marker, isDashed = false }: SwatchProps) {
  const middle = LEGEND_SWATCH.height / 2;

  return (
    <svg
      aria-hidden="true"
      className="flex-none"
      height={LEGEND_SWATCH.height}
      viewBox={`0 0 ${LEGEND_SWATCH.width} ${LEGEND_SWATCH.height}`}
      width={LEGEND_SWATCH.width}
    >
      <line
        className={line}
        strokeDasharray={isDashed ? REFERENCE_DASH : undefined}
        strokeWidth={isDashed ? REFERENCE_LINE_WIDTH : LINE_WIDTH}
        x1={0}
        x2={LEGEND_SWATCH.width}
        y1={middle}
        y2={middle}
      />
      {marker !== undefined && (
        <circle
          className={marker}
          cx={LEGEND_SWATCH.width / 2}
          cy={middle}
          r={MARKER_RADIUS}
          strokeWidth={MARKER_RING_WIDTH}
        />
      )}
    </svg>
  );
}

function Legend({ series }: { series: readonly CurveSeries[] }) {
  return (
    <ul aria-label="圖例" className="flex flex-wrap gap-x-6 gap-y-2 text-small text-secondary">
      {series.map(({ id, label }) => (
        <li className="flex items-center gap-2" key={id}>
          <Swatch {...SERIES_STYLE[id]} />
          {label}
        </li>
      ))}
      <li className="flex items-center gap-2">
        <Swatch isDashed line="stroke-muted" />
        完全校準（預測 = 實際）
      </li>
    </ul>
  );
}

type CalibrationCurveProps = {
  /** 哪一段資料，例如「測試 Test」。 */
  splitLabel: string;
  /** 要畫的曲線；沒有任何一格的曲線不會傳進來。 */
  series: readonly CurveSeries[];
};

/**
 * 校準曲線（Reliability Diagram）：橫軸是每一格預測的停利機率的平均，縱軸是那一格實際停利的比例。
 * 點越貼近對角線，預測的機率越接近實際發生的比例。點上的 n 是那一格的樣本數。
 */
export function CalibrationCurve({ splitLabel, series }: CalibrationCurveProps) {
  // 樣本數標在模型最後輸出的那條曲線上（有校準就是校準後的）。
  const primary = series.find(({ id }) => id === "calibrated") ?? series[0];

  return (
    <figure className="flex min-w-0 flex-col gap-3">
      <svg
        aria-label={`${splitLabel}的校準曲線：橫軸是預測的停利機率，縱軸是實際停利的比例`}
        className="w-full max-w-120"
        role="img"
        viewBox={`0 0 ${VIEW_BOX.width} ${VIEW_BOX.height}`}
      >
        <Axes />
        <ReferenceLine />
        {series.map((item) => (
          <SeriesMarks key={item.id} series={item} />
        ))}
        {primary !== undefined && <CountLabels points={primary.points} />}
      </svg>
      <figcaption className="flex flex-col gap-2">
        <Legend series={series} />
        <p className="text-small text-muted">
          n 是那一格的樣本數；擠在一起的格只標其中幾個，每一格的數字都在下方的表格。
        </p>
      </figcaption>
    </figure>
  );
}
