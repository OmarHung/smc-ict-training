import { TIMEFRAMES } from "@/types/market";

const TIMEFRAME_CODES: readonly string[] = TIMEFRAMES;

/** 時間框架由短到長的順序；不認得的代碼排在最後。 */
export function timeframeRank(code: string): number {
  const index = TIMEFRAME_CODES.indexOf(code);
  return index === -1 ? TIMEFRAME_CODES.length : index;
}

/** 依時間框架由短到長比較（後端回傳的是字母順序：15m、1D、1H…）。 */
export function compareTimeframes(a: string, b: string): number {
  return timeframeRank(a) - timeframeRank(b);
}
