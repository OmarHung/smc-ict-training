import type { GroupMetric } from "@/types/backtest";

/** 「整體」這個維度只有一組（全部交易），內容與績效報告重複。 */
const OVERALL_DIMENSION = "overall";

/** 一筆交易可以屬於多個時段的那個維度。 */
export const SESSION_DIMENSION = "session";

/** 後端把交易不到這個筆數的分組標成 `is_small_sample`（metrics.py 的 MIN_TRADES_FOR_STATISTICS）。 */
export const SMALL_SAMPLE_TRADES = 30;

/**
 * 可以切換的維度與順序：後端的選項（`GET /backtests/options` 的 `dimensions`）還不知道時，
 * 改用回應裡實際出現的維度，依出現的先後。
 */
export function listDimensions(
  dimensions: readonly string[] | null,
  groups: readonly GroupMetric[],
): string[] {
  return [...new Set(dimensions ?? groups.map((group) => group.dimension))];
}

/**
 * 一開始看哪一個維度：第一個不是「整體」的——整體只有一列，而且就是上面績效報告的數字，
 * 分組才是這個區塊要回答的問題。只有「整體」可以選時就是它；沒有任何維度時是 null。
 */
export function defaultDimension(available: readonly string[]): string | null {
  return available.find((dimension) => dimension !== OVERALL_DIMENSION) ?? available[0] ?? null;
}

/**
 * 目前顯示的維度：使用者選的那一個；還沒有選、或選的已經不在清單裡時用預設的。
 */
export function resolveDimension(
  chosen: string | null,
  available: readonly string[],
): string | null {
  return chosen !== null && available.includes(chosen) ? chosen : defaultDimension(available);
}

/** 某個維度底下的各組，順序與後端回傳的相同。 */
export function selectGroups(groups: readonly GroupMetric[], dimension: string | null): GroupMetric[] {
  return groups.filter((group) => group.dimension === dimension);
}

/** 這一組付出的交易成本：手續費、滑價與點差、資金費率。 */
export function groupCost(group: Pick<GroupMetric, "fees" | "slippage" | "funding">): number {
  return group.fees + group.slippage + group.funding;
}

/** 這些分組裡有沒有樣本太少的：有的話表格上方要說明那個標記的意思。 */
export function hasSmallSample(groups: readonly GroupMetric[]): boolean {
  return groups.some((group) => group.is_small_sample);
}
