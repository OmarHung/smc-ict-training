import { EMPTY_VALUE, formatDecimal, formatUtcMinute } from "@/lib/format";

/**
 * 模擬交易各處共用的格式：後端沒有的值一律是破折號，不補 0，也不從其他數字推算。
 */

/** 價格或口數這類不固定小數位數的值；沒有的時候是破折號。 */
export function decimalOrEmpty(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatDecimal(value);
}

/** 時間（精確到分鐘，UTC）；沒有的時候是破折號。 */
export function momentOrEmpty(value: string | null): string {
  return value === null ? EMPTY_VALUE : formatUtcMinute(value);
}

/**
 * 後端以日期表示的「某一天」（例如當日損益是哪一天）：那是 UTC 的一天，不是使用者所在時區的一天，
 * 所以日期後面標示 UTC；沒有的時候是破折號。
 */
export function utcDayOrEmpty(day: string | null): string {
  return day === null ? EMPTY_VALUE : `${day} UTC`;
}
