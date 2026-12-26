import { TIMEFRAMES, type Timeframe } from "@/types/market";

const TIMEFRAME_CODES: readonly string[] = TIMEFRAMES;

const MS_PER_MINUTE = 60_000;

/**
 * 每個時間框架一根 K 線有幾分鐘。鍵就是 `TIMEFRAMES` 的代碼：
 * 那邊新增一個時間框架而這裡沒有補上長度時，型別檢查會失敗，兩份不會各走各的。
 */
const TIMEFRAME_MINUTES: Readonly<Record<Timeframe, number>> = {
  "1m": 1,
  "5m": 5,
  "15m": 15,
  "1H": 60,
  "4H": 240,
  "1D": 1_440,
};

function isTimeframe(code: string): code is Timeframe {
  return TIMEFRAME_CODES.includes(code);
}

/** 一根 K 線有多長（毫秒）；後端新增、這裡不認得的時間框架是 null。 */
export function timeframeDurationMs(code: string): number | null {
  return isTimeframe(code) ? TIMEFRAME_MINUTES[code] * MS_PER_MINUTE : null;
}

/** 時間框架由短到長的順序；不認得的代碼排在最後。 */
export function timeframeRank(code: string): number {
  const index = TIMEFRAME_CODES.indexOf(code);
  return index === -1 ? TIMEFRAME_CODES.length : index;
}

/** 依時間框架由短到長比較（後端回傳的是字母順序：15m、1D、1H…）。 */
export function compareTimeframes(a: string, b: string): number {
  return timeframeRank(a) - timeframeRank(b);
}
