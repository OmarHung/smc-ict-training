/**
 * 圖表（canvas）的顏色與字型。
 * 數值來自 globals.css 的 `chart-canvas`，也就是全站的 design token，這裡不寫死任何色碼。
 */

const COLOR_VARIABLES = {
  background: "--chart-background",
  text: "--chart-text",
  grid: "--chart-grid",
  border: "--chart-border",
  crosshair: "--chart-crosshair",
  label: "--chart-label",
  up: "--chart-up",
  down: "--chart-down",
  unclosed: "--chart-unclosed",
  neutral: "--chart-neutral",
  session: "--chart-session",
  killzone: "--chart-killzone",
  macro: "--chart-macro",
} as const;

export type ChartColorName = keyof typeof COLOR_VARIABLES;

export type ChartColors = Record<ChartColorName, string>;

export interface ChartTheme {
  colors: ChartColors;
  fontFamily: string;
  /** 座標軸文字的大小（px）。 */
  fontSize: number;
}

const HEX_COLOR_PATTERN = /^#[0-9a-f]{6}$/i;
const MAX_ALPHA_BYTE = 255;
const HEX_RADIX = 16;
const HEX_BYTE_LENGTH = 2;

function readColor(styles: CSSStyleDeclaration, name: ChartColorName): string {
  const value = styles.getPropertyValue(COLOR_VARIABLES[name]).trim();
  if (value === "") {
    throw new Error(
      `找不到圖表的顏色變數 ${COLOR_VARIABLES[name]}：圖表容器必須套用 globals.css 的 chart-canvas。`,
    );
  }
  return value;
}

/**
 * 從圖表容器讀取顏色與字型。容器要套用 `chart-canvas`（顏色）、
 * `figure`（等寬字型）與字級的 utility。
 *
 * @throws 容器沒有套用 `chart-canvas`、讀不到顏色變數時
 */
export function readChartTheme(container: Element): ChartTheme {
  const styles = getComputedStyle(container);
  const names = Object.keys(COLOR_VARIABLES) as ChartColorName[];
  const colors = Object.fromEntries(
    names.map((name) => [name, readColor(styles, name)]),
  ) as ChartColors;

  return { colors, fontFamily: styles.fontFamily, fontSize: Number.parseFloat(styles.fontSize) };
}

/**
 * 替 `#rrggbb` 的顏色加上透明度（0 到 1）。
 * 其他格式的顏色原樣回傳：目前的 token 都是六位數的色碼。
 */
export function withAlpha(color: string, alpha: number): string {
  if (!HEX_COLOR_PATTERN.test(color)) {
    return color;
  }
  const clamped = Math.min(Math.max(alpha, 0), 1);
  const alphaByte = Math.round(clamped * MAX_ALPHA_BYTE)
    .toString(HEX_RADIX)
    .padStart(HEX_BYTE_LENGTH, "0");
  return `${color}${alphaByte}`;
}
