import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { isNotFoundError } from "@/services/apiError";
import type { BacktestDetail, BacktestResultSummary } from "@/types/backtest";

import { describeBacktestStage } from "./backtestLabels";
import { defaultVariant, findBaseline } from "./backtests";

/** 回測明細頁的畫面狀態：標題下方的一句話、還沒有結果時的說明，以及目前看的是哪個策略。 */

type JobProgress = Pick<BacktestDetail, "status" | "stage" | "results">;

/** 後端明確表示沒有這個回測（404 NOT_FOUND）：這不是故障，要直接說找不到。 */
export function isBacktestMissing(view: ResourceView<BacktestDetail>): boolean {
  return view.kind === "error" && isNotFoundError(view.error);
}

function describeReadyState(job: JobProgress): string {
  switch (job.status) {
    case "pending":
      return "回測在等待執行，還沒有結果。";
    case "running":
      return job.stage === null
        ? "回測執行中，還沒有結果。"
        : `回測執行中（階段：${describeBacktestStage(job.stage)}），還沒有結果。`;
    case "failed":
      return "回測失敗，沒有結果。";
    case "succeeded":
      return `回測已完成，共 ${formatCount(job.results.length)} 個策略。`;
  }
}

/** 頁面標題下方的說明：載入中、找不到、取得失敗，以及回測目前的狀態。 */
export function describeBacktestState(view: ResourceView<BacktestDetail>): string {
  if (view.kind === "loading") {
    return "正在讀取回測…";
  }
  if (view.kind === "error") {
    return isBacktestMissing(view) ? "找不到這個回測。" : "目前無法取得這個回測。";
  }
  return describeReadyState(view.data);
}

/** 回測還沒有結果時，「回測結果」那張卡片上的說明：現在在做什麼、之後這裡會有什麼。 */
export function describeProgress(job: Pick<JobProgress, "status" | "stage">): string {
  const stage = job.stage === null ? null : describeBacktestStage(job.stage);
  switch (job.status) {
    case "pending":
      return "回測在等待執行，還沒有任何結果。開始執行之後這裡會顯示目前的階段。";
    case "running":
      return stage === null
        ? "回測執行中，還沒有任何結果。完成之後這裡會顯示績效報告、權益曲線與交易明細。"
        : `回測執行中，目前的階段：${stage}。完成之後這裡會顯示績效報告、權益曲線與交易明細。`;
    case "failed":
      return stage === null
        ? "回測失敗，沒有任何結果。"
        : `回測在「${stage}」這個階段失敗，沒有任何結果。`;
    case "succeeded":
      return "回測已經完成，但後端沒有回傳任何策略的結果。";
  }
}

type Strategy = Pick<BacktestResultSummary, "variant" | "is_baseline">;

/**
 * 目前要看的策略：使用者選的那一個；還沒有選、或選的那個已經不在結果裡時是基準。
 * 回測沒有任何結果時是 null。
 */
export function pickResult<Result extends Strategy>(
  results: readonly Result[],
  selectedVariant: string | null,
): Result | null {
  const variant = selectedVariant ?? defaultVariant(results);
  const selected = results.find((result) => result.variant === variant);
  return selected ?? findBaseline(results) ?? results[0] ?? null;
}
