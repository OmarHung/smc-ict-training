import { hasActiveAnalysisRuns } from "@/hooks/useAnalysisRuns";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { AnalysisRun } from "@/types/analysis";

import { labelFor, RESULT_COUNT_LABELS } from "./labels";

/**
 * 分析是否已經完成並寫入結果。`bars_processed`、`missing_bars` 這些數字只在完成時才寫入，
 * 之前一律是 0：沒完成的分析不可以把 0 當成「處理了 0 根」來顯示。
 */
export function hasFinishedSuccessfully(run: Pick<AnalysisRun, "status">): boolean {
  return run.status === "succeeded";
}

/**
 * 這次分析在畫面上是否提供「重新執行」：只有失敗的分析。
 * 等待中 / 執行中的分析後端也接受（只是重新派送），但那是處理 worker 異常的手段，不放在清單上。
 */
export function canRetryRun(run: Pick<AnalysisRun, "status">): boolean {
  return run.status === "failed";
}

/** 一類結果的筆數。 */
export interface ResultCount {
  key: string;
  label: string;
  count: number;
}

/**
 * 各類結果的筆數，認得的類別依固定的順序排在前面，
 * 後端之後新增的類別以它的 key 列在後面，不會被藏起來。
 */
export function listResultCounts(counts: AnalysisRun["result_counts"]): ResultCount[] {
  if (counts === null) {
    return [];
  }
  const knownKeys = Object.keys(RESULT_COUNT_LABELS).filter((key) => key in counts);
  const otherKeys = Object.keys(counts)
    .filter((key) => !(key in RESULT_COUNT_LABELS))
    .sort();

  return [...knownKeys, ...otherKeys].map((key) => ({
    key,
    label: labelFor(RESULT_COUNT_LABELS, key),
    count: counts[key],
  }));
}

function countActiveRuns(runs: readonly AnalysisRun[]): number {
  return runs.filter((run) => hasActiveAnalysisRuns([run])).length;
}

/** 頁面標題下方的說明：載入中、取得失敗、有資料三種情況各有一句，數字由清單本身算出來。 */
export function describeAnalysisRuns(view: ResourceView<readonly AnalysisRun[]>): string {
  if (view.kind === "loading") {
    return "正在讀取分析紀錄…";
  }
  if (view.kind === "error") {
    return "目前無法取得分析紀錄。";
  }
  if (view.data.length === 0) {
    return "還沒有任何分析。";
  }
  const activeCount = countActiveRuns(view.data);
  const progress = activeCount === 0 ? "" : `，其中 ${formatCount(activeCount)} 次進行中`;
  return `最近 ${formatCount(view.data.length)} 次分析${progress}。`;
}
