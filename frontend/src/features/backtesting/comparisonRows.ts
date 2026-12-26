import { EMPTY_VALUE, formatCount, formatUtcMinute } from "@/lib/format";
import type { StatusPresentation } from "@/lib/status";
import type { BacktestResult, ComparisonSegment } from "@/types/backtest";

import { formatRInterval } from "./backtestFormat";
import { describeOverallVerdict } from "./backtestLabels";

/**
 * 「AI 過濾與基準的比較」表格的內容：每個 AI 策略一列。
 * 所有的值都直接來自後端的 `comparison`；這裡不從績效數字推論任何結論。
 */

/** 加上模型門檻的策略（基準以外的）。 */
export function listAiResults<Result extends Pick<BacktestResult, "is_baseline">>(
  results: readonly Result[],
): Result[] {
  return results.filter((result) => !result.is_baseline);
}

function count(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatCount(value);
}

/**
 * 基準的交易被模型留下、濾掉了幾筆，以及過濾之後多交易了幾筆。
 * 那一段沒有比較（null）時是破折號。
 */
export function describeSelectionCounts(segment: ComparisonSegment | null): string {
  if (segment === null) {
    return EMPTY_VALUE;
  }
  const removed = segment.removed === null ? null : segment.removed.trades;
  return `留下 ${count(segment.kept)} / 濾掉 ${count(removed)} / 新增 ${count(segment.added)}`;
}

/** 後端分不出樣本外的期間時，界線與樣本內的筆數都寫「不知道」，不留一個像是「沒有」的破折號。 */
export const UNKNOWN_BOUNDARY = "不知道";

/** 這個策略有幾筆交易的 Setup 成立在樣本外起點之前；後端數不出來時是「不知道」。 */
export function describeInSampleShare(
  result: Pick<BacktestResult, "in_sample_trades" | "trade_count">,
): string {
  if (result.in_sample_trades === null) {
    return UNKNOWN_BOUNDARY;
  }
  return `${formatCount(result.in_sample_trades)} / ${formatCount(result.trade_count)}`;
}

/** 一個 AI 策略與基準的比較，值都已經整理成文字。 */
export interface ComparisonRow {
  /** 這一列是哪個策略；結論與樣本內的標記由它決定。 */
  result: BacktestResult;
  /** 樣本外的挑選提升：平均與 95% 信賴區間。 */
  outOfSampleLift: string;
  outOfSampleCounts: string;
  overallCounts: string;
  /** 整段回測的結論；後端沒有附上比較時是 null。 */
  overallVerdict: StatusPresentation | null;
  inSampleShare: string;
  outOfSampleFrom: string;
}

function buildRow(result: BacktestResult): ComparisonRow {
  const { comparison } = result;
  const outOfSample = comparison === null ? null : comparison.out_of_sample;
  const overall = comparison === null ? null : comparison.all;

  return {
    result,
    outOfSampleLift: formatRInterval(outOfSample === null ? null : outOfSample.selection_lift),
    outOfSampleCounts: describeSelectionCounts(outOfSample),
    overallCounts: describeSelectionCounts(overall),
    overallVerdict:
      overall === null
        ? null
        : describeOverallVerdict(overall.verdict, {
            isBoundaryKnown: result.out_of_sample_from !== null,
          }),
    inSampleShare: describeInSampleShare(result),
    outOfSampleFrom:
      result.out_of_sample_from === null
        ? UNKNOWN_BOUNDARY
        : formatUtcMinute(result.out_of_sample_from),
  };
}

/** 每個 AI 策略一列，順序與後端回傳的相同。只有基準時是空的。 */
export function buildComparisonRows(results: readonly BacktestResult[]): ComparisonRow[] {
  return listAiResults(results).map(buildRow);
}
