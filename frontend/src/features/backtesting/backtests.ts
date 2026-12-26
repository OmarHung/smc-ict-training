import { hasActiveBacktests } from "@/hooks/useBacktests";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { StatusPresentation } from "@/lib/status";
import type { BacktestJob, BacktestResultSummary } from "@/types/backtest";

import { describeVerdict } from "./backtestLabels";

type JobStatus = Pick<BacktestJob, "status">;

/** 回測明細的網址；清單與建立成功的訊息都連到這裡。 */
export function backtestHref(jobId: string): string {
  return `/backtests/${encodeURIComponent(jobId)}`;
}

/** 回測清單的網址。 */
export const BACKTESTS_HREF = "/backtests";

/**
 * 這個回測在畫面上是否提供重新執行：所有還沒有成功的回測。
 * 失敗的會回到等待中重新執行；等待中 / 執行中的後端只是重新派送，用在 worker 異常、工作卡住的時候。
 */
export function canRetryBacktest(job: JobStatus): boolean {
  return job.status !== "succeeded";
}

/** 重新執行按鈕上的文字：平常的，以及請求還在路上時的。 */
export interface RetryActionLabels {
  idle: string;
  busy: string;
}

/** 按鈕的名稱照後端實際會做的事：失敗的回測是重新執行，等待中 / 執行中的只是重新派送。 */
export function describeRetryAction(job: JobStatus): RetryActionLabels {
  return job.status === "failed"
    ? { idle: "重新執行", busy: "重新執行中…" }
    : { idle: "重新派送", busy: "重新派送中…" };
}

/** 頁面標題下方的說明：載入中、取得失敗、有資料三種情況各有一句，數字由清單本身算出來。 */
export function describeBacktests(view: ResourceView<readonly BacktestJob[]>): string {
  if (view.kind === "loading") {
    return "正在讀取回測…";
  }
  if (view.kind === "error") {
    return "目前無法取得回測。";
  }
  if (view.data.length === 0) {
    return "還沒有任何回測。";
  }
  const activeCount = view.data.filter((job) => hasActiveBacktests([job])).length;
  const progress = activeCount === 0 ? "" : `，其中 ${formatCount(activeCount)} 個進行中`;
  return `最近 ${formatCount(view.data.length)} 個回測${progress}。`;
}

/** 所有績效數字旁邊都要有的說明：這些數字扣掉了哪些成本。 */
export const COSTS_INCLUDED_NOTE = "已扣除交易成本（手續費、滑價與點差、資金費率）";

/** 沒有扣成本的數字（只當作對照）一律標上這兩個字。 */
export const BEFORE_COSTS_LABEL = "未扣成本";

type InSampleCounts = Pick<
  BacktestResultSummary,
  "is_baseline" | "in_sample_trades" | "trade_count"
>;

/** 這個策略的交易裡有沒有模型看過答案的期間（樣本內）的。基準沒有這個概念（null）。 */
export function hasInSampleTrades(result: Pick<InSampleCounts, "in_sample_trades">): boolean {
  return result.in_sample_trades !== null && result.in_sample_trades > 0;
}

/**
 * 加上模型的策略，但後端分不出樣本外的期間（模型的資料集沒有可用的時間切分）：
 * `in_sample_trades` 是 null，意思是「不知道」，不是「沒有」。
 * 基準也是 null，但那是因為它沒有模型；沒有任何交易的策略沒有績效可以高估。
 */
export function hasUnknownSamplePeriod(result: InSampleCounts): boolean {
  return !result.is_baseline && result.in_sample_trades === null && result.trade_count > 0;
}

/**
 * 這個策略的績效不能當作模型的成果：有交易在模型看過答案的期間，或不知道有沒有。
 * 這種策略的正報酬與逐筆的獲利都不用獲利的顏色。
 */
export function isPerformanceOverstated(result: InSampleCounts): boolean {
  return hasInSampleTrades(result) || hasUnknownSamplePeriod(result);
}

/** 不知道樣本外界線的策略旁邊的標記。 */
export const UNKNOWN_SAMPLE_PERIOD_NOTE = "不知道樣本外的界線：不能當作模型有效的證據";

/**
 * 績效數字旁邊的標記：這個策略有幾筆交易在樣本內，整體績效因此高估；
 * 或後端分不出樣本外的期間。兩者都不是時不需要標記（null）。
 */
export function describeInSample(result: InSampleCounts): string | null {
  if (hasUnknownSamplePeriod(result)) {
    return UNKNOWN_SAMPLE_PERIOD_NOTE;
  }
  if (result.in_sample_trades === null || result.in_sample_trades <= 0) {
    return null;
  }
  const inSample = formatCount(result.in_sample_trades);
  return `含樣本內 ${inSample} / ${formatCount(result.trade_count)} 筆：績效高估`;
}

type SampleSize = Pick<BacktestResultSummary, "is_small_sample" | "trade_count">;

/**
 * 績效數字旁邊的標記：交易太少（後端的 `is_small_sample`），統計量的不確定性很大。
 * 完全沒有交易的策略有自己的標記，這裡不重複（null）。
 */
export function describeSmallSample(result: SampleSize): string | null {
  if (!result.is_small_sample || result.trade_count <= 0) {
    return null;
  }
  return `只有 ${formatCount(result.trade_count)} 筆交易：樣本太少`;
}

/**
 * 報酬率與損益用什麼顏色：
 * - `positive` / `negative`：真的賺或賠；
 * - `overstated`：數字是正的，但包含樣本內的交易（或不知道有沒有）——不能用獲利的顏色呈現；
 * - `uncertain`：數字是正的，但交易太少，可能只是運氣——同樣不用獲利的顏色；
 * - `neutral`：沒有交易，或剛好是 0。
 * 虧損不論樣本大小都照實用虧損的顏色：要避免的是把沒有被證明的結果呈現成成果。
 */
export type ReturnTone = "positive" | "negative" | "overstated" | "uncertain" | "neutral";

type ReturnFigures = InSampleCounts &
  Pick<BacktestResultSummary, "total_return_pct" | "is_small_sample">;

export function resolveReturnTone(result: ReturnFigures): ReturnTone {
  if (result.trade_count === 0 || result.total_return_pct === 0) {
    return "neutral";
  }
  if (result.total_return_pct < 0) {
    return "negative";
  }
  if (isPerformanceOverstated(result)) {
    return "overstated";
  }
  return result.is_small_sample ? "uncertain" : "positive";
}

/**
 * 策略與基準比較的結論，只用後端的 `verdict`（只根據樣本外）。
 * 基準本身沒有結論（null）；不會從績效數字推論任何結論。
 */
export function resolveVerdict(
  result: Pick<BacktestResultSummary, "verdict">,
): StatusPresentation | null {
  return result.verdict === null ? null : describeVerdict(result.verdict);
}

/** 清單裡的基準策略（純規則）；回測還沒有結果時沒有。 */
export function findBaseline<Result extends Pick<BacktestResultSummary, "is_baseline">>(
  results: readonly Result[],
): Result | null {
  return results.find((result) => result.is_baseline) ?? null;
}

/** 一開始看哪一個策略：基準；沒有標示基準時是第一個。沒有任何策略時是 null。 */
export function defaultVariant(
  results: readonly Pick<BacktestResultSummary, "variant" | "is_baseline">[],
): string | null {
  return (findBaseline(results) ?? results[0])?.variant ?? null;
}
