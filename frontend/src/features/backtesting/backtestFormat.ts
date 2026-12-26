import { EMPTY_VALUE, formatCount, formatFixed } from "@/lib/format";
import { formatR } from "@/lib/setupFacts";

/**
 * 回測報告裡的數字怎麼顯示。沒有值（null、或不是有限的數值）一律顯示破折號，不用 0 代替：
 * 「沒有交易所以算不出勝率」和「勝率是 0%」是兩回事。
 */

const MONEY_FRACTION_DIGITS = 2;
const PERCENT_FRACTION_DIGITS = 2;
const RATE_FRACTION_DIGITS = 1;
const RATIO_FRACTION_DIGITS = 2;
const SCORE_FRACTION_DIGITS = 4;
const PERCENT = 100;

const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;
const HOURS_PER_DAY = 24;

type OptionalNumber = number | null | undefined;

function isMissing(value: OptionalNumber): value is null | undefined {
  return value === null || value === undefined || !Number.isFinite(value);
}

/** 固定小數位數並加上正負號；四捨五入之後是 0 時不帶正負號（不顯示 `+0.00`、`-0.00`）。 */
function formatSigned(value: number, fractionDigits: number): string {
  const text = formatFixed(value, fractionDigits);
  const isRoundedToZero = text === formatFixed(0, fractionDigits);
  return value > 0 && !isRoundedToZero ? `+${text}` : text;
}

/** 金額（報價幣），固定兩位小數：`10,000.00`。 */
export function formatMoney(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : formatFixed(value, MONEY_FRACTION_DIGITS);
}

/** 損益：金額加上正負號，`+23,017.10`、`-1,591.47`。 */
export function formatSignedMoney(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : formatSigned(value, MONEY_FRACTION_DIGITS);
}

/** 已經是百分比的值（例如回撤 20.83 代表 20.83%）：`20.83%`。 */
export function formatPercent(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : `${formatFixed(value, PERCENT_FRACTION_DIGITS)}%`;
}

/** 報酬率這類有方向的百分比：`+230.17%`、`-15.91%`。 */
export function formatSignedPercent(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : `${formatSigned(value, PERCENT_FRACTION_DIGITS)}%`;
}

/** 0 到 1 的比例（勝率）顯示成百分比，固定一位小數：`35.4%`。 */
export function formatRate(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : `${formatFixed(value * PERCENT, RATE_FRACTION_DIGITS)}%`;
}

/** 比值（獲利因子、Sharpe…），固定兩位小數。 */
export function formatRatio(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : formatFixed(value, RATIO_FRACTION_DIGITS);
}

/** 以風險為單位的值：`+0.95 R`。 */
export function formatOptionalR(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : formatR(value);
}

/** 筆數；報告裡缺少時顯示破折號。 */
export function formatOptionalCount(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : formatCount(value);
}

/** 模型的分數（機率或預測的淨 R），固定四位小數。 */
export function formatScore(value: OptionalNumber): string {
  return isMissing(value) ? EMPTY_VALUE : formatFixed(value, SCORE_FRACTION_DIGITS);
}

/** 上下界。 */
export interface RangeValues {
  low: number | null;
  high: number | null;
}

/** 平均與上下界。 */
export interface IntervalValues extends RangeValues {
  mean: number | null;
}

function formatBounds(range: RangeValues | null, format: (value: number) => string): string | null {
  if (range === null || isMissing(range.low) || isMissing(range.high)) {
    return null;
  }
  return `${format(range.low)} ～ ${format(range.high)}`;
}

/** 勝率的信賴區間：`28.1% ～ 43.5%`。缺任何一邊都不顯示。 */
export function formatRateRange(range: RangeValues | null): string {
  return formatBounds(range, formatRate) ?? EMPTY_VALUE;
}

/** 以 R 為單位的信賴區間：`+0.59 R ～ +1.29 R`。缺任何一邊都不顯示。 */
export function formatRRange(range: RangeValues | null): string {
  return formatBounds(range, formatR) ?? EMPTY_VALUE;
}

/** 以 R 為單位的平均與信賴區間：`+2.15 R（+1.57 R ～ +2.74 R）`。三個數字缺任何一個都不顯示。 */
export function formatRInterval(interval: IntervalValues | null): string {
  const bounds = formatBounds(interval, formatR);
  if (interval === null || bounds === null || isMissing(interval.mean)) {
    return EMPTY_VALUE;
  }
  return `${formatR(interval.mean)}（${bounds}）`;
}

/** 持有時間：`2 天 3 小時`、`7 小時 14 分`、`45 分`；不到一分鐘顯示秒數。 */
export function formatDuration(seconds: OptionalNumber): string {
  if (isMissing(seconds) || seconds < 0) {
    return EMPTY_VALUE;
  }
  if (seconds < SECONDS_PER_MINUTE) {
    return `${formatCount(Math.round(seconds))} 秒`;
  }
  const totalMinutes = Math.round(seconds / SECONDS_PER_MINUTE);
  const minutes = totalMinutes % MINUTES_PER_HOUR;
  const totalHours = Math.floor(totalMinutes / MINUTES_PER_HOUR);
  if (totalHours === 0) {
    return `${minutes} 分`;
  }
  const hours = totalHours % HOURS_PER_DAY;
  const days = Math.floor(totalHours / HOURS_PER_DAY);
  return days === 0 ? `${hours} 小時 ${minutes} 分` : `${formatCount(days)} 天 ${hours} 小時`;
}
