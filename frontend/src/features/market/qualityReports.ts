import type { QualityReport, QualityStatus } from "@/types/market";

/**
 * 只需要留意、資料本身沒有被拒絕的問題代碼。
 * `stale_unclosed`：收盤時間已過，但還沒確認為已收盤（報告狀態是 warn）。
 * 其餘的代碼（`out_of_range`、`unparsable_row`…）都是被拒絕的資料，包含後端之後新增的。
 */
const WARNING_ISSUE_CODES: ReadonlySet<string> = new Set(["stale_unclosed"]);

/** 問題的嚴重程度，決定明細裡代碼的顏色。 */
export type IssueSeverity = "warning" | "rejected";

export function resolveIssueSeverity(code: string): IssueSeverity {
  return WARNING_ISSUE_CODES.has(code) ? "warning" : "rejected";
}

/** 需要有人看的報告才能展開：不是 pass，或是記錄了缺漏區段 / 問題明細。 */
export function hasQualityDetail(report: QualityReport): boolean {
  return report.status !== "pass" || report.gaps.length > 0 || report.issues.length > 0;
}

/** 各種狀態的報告數量。 */
export function countByQualityStatus(
  reports: readonly QualityReport[],
): Record<QualityStatus, number> {
  const count = (status: QualityStatus) =>
    reports.filter((report) => report.status === status).length;

  return { pass: count("pass"), warn: count("warn"), fail: count("fail") };
}

/** 展開或收合一份報告；回傳新的集合，不改動原本的。 */
export function toggleExpanded(expanded: ReadonlySet<number>, reportId: number): Set<number> {
  const next = new Set(expanded);
  if (!next.delete(reportId)) {
    next.add(reportId);
  }
  return next;
}
