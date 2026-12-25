import { TickMarkType, type PriceFormatBuiltIn, type Time } from "lightweight-charts";

import { formatDecimal, formatFixed } from "@/lib/format";

const MS_PER_SECOND = 1000;

/** 價格小數位數的上限，足以涵蓋交易所最小的 tick size。 */
const MAX_PRICE_DECIMALS = 12;

/** 乘上 10 的次方之後，與最接近的整數相差在這個比例以內就當成整數（抵銷浮點誤差）。 */
const INTEGER_TOLERANCE = 1e-9;

const ISO_DATE_END = 10;
const ISO_MONTH_END = 7;
const ISO_YEAR_END = 4;
const ISO_MONTH_START = 5;
const ISO_TIME_START = 11;
const ISO_MINUTE_END = 16;
const ISO_SECOND_END = 19;
const DATE_PART_LENGTH = 2;

function toIso(epochSeconds: number): string {
  return new Date(epochSeconds * MS_PER_SECOND).toISOString();
}

function pad(value: number): string {
  return String(value).padStart(DATE_PART_LENGTH, "0");
}

/**
 * 時間軸刻度的文字，一律是 UTC、不受瀏覽器語系影響：
 * 年 `2026`、月 `2026-12`、日 `12-25`、時間 `15:00`。
 * 這張圖只使用 UTC 時間戳；其他型別回傳 null，交給圖表內建的格式。
 */
export function formatTickMark(time: Time, tickMarkType: TickMarkType): string | null {
  if (typeof time !== "number") {
    return null;
  }
  const iso = toIso(time);
  switch (tickMarkType) {
    case TickMarkType.Year:
      return iso.slice(0, ISO_YEAR_END);
    case TickMarkType.Month:
      return iso.slice(0, ISO_MONTH_END);
    case TickMarkType.DayOfMonth:
      return iso.slice(ISO_MONTH_START, ISO_DATE_END);
    case TickMarkType.Time:
      return iso.slice(ISO_TIME_START, ISO_MINUTE_END);
    case TickMarkType.TimeWithSeconds:
      return iso.slice(ISO_TIME_START, ISO_SECOND_END);
  }
}

/** 十字線在時間軸上的標籤：`YYYY-MM-DD HH:mm`（UTC）。 */
export function formatCrosshairTime(time: Time): string {
  if (typeof time === "number") {
    const iso = toIso(time);
    return `${iso.slice(0, ISO_DATE_END)} ${iso.slice(ISO_TIME_START, ISO_MINUTE_END)}`;
  }
  if (typeof time === "string") {
    return time;
  }
  return `${time.year}-${pad(time.month)}-${pad(time.day)}`;
}

/** 表示 `step` 需要幾位小數（`0.1` → 1、`0.01` → 2、`5` → 0）。 */
export function decimalPlaces(step: number): number {
  for (let places = 0; places < MAX_PRICE_DECIMALS; places += 1) {
    const scaled = step * 10 ** places;
    const nearest = Math.round(scaled);
    // nearest 至少是 1：很小的 step（例如 0.00000001）不可以因為四捨五入成 0 而被當成整數。
    if (nearest >= 1 && Math.abs(scaled - nearest) <= INTEGER_TOLERANCE * nearest) {
      return places;
    }
  }
  return MAX_PRICE_DECIMALS;
}

/** 價格要顯示的小數位數；合約規格還沒同步（或不合理）時為 null。 */
export function resolvePricePrecision(tickSize: number | null): number | null {
  if (tickSize === null || !Number.isFinite(tickSize) || tickSize <= 0) {
    return null;
  }
  return decimalPlaces(tickSize);
}

/** 畫面上的價格：知道 tick size 時依它的小數位數顯示，否則照實顯示後端回傳的數值。 */
export function formatPrice(value: number, precision: number | null): string {
  return precision === null ? formatDecimal(value) : formatFixed(value, precision);
}

/** 依 tick size 決定價格軸的格式；沒有 tick size 時回傳 null，沿用圖表內建的格式。 */
export function toPriceFormat(tickSize: number | null): PriceFormatBuiltIn | null {
  const precision = resolvePricePrecision(tickSize);
  if (tickSize === null || precision === null) {
    return null;
  }
  return { type: "price", precision, minMove: tickSize };
}
