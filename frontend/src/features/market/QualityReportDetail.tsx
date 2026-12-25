import { formatCount, formatUtcMinute } from "@/lib/format";
import type { QualityGap, QualityIssue, QualityReport } from "@/types/market";

import { resolveIssueSeverity, type IssueSeverity } from "./qualityReports";

const LIST_CLASSES = "flex max-h-60 flex-col gap-1 overflow-y-auto";

function GapItem({ gap }: { gap: QualityGap }) {
  return (
    <li className="flex flex-wrap gap-x-3">
      <span className="figure text-secondary">
        {formatUtcMinute(gap.start)} → {formatUtcMinute(gap.end)}
      </span>
      <span className="text-warning">
        缺 <span className="figure">{formatCount(gap.missing)}</span> 根
      </span>
    </li>
  );
}

/** 問題發生的位置：K 線用開盤時間，匯入檔案裡無法解析的資料用列號。 */
function describeIssueLocation(issue: QualityIssue): string | null {
  if (issue.open_time != null) {
    return formatUtcMinute(issue.open_time);
  }
  return issue.row != null ? `第 ${formatCount(issue.row)} 列` : null;
}

/** 被拒絕的資料用紅色；只需要留意的問題（例如收盤時間已過卻還沒確認）用琥珀色。 */
const SEVERITY_CLASSES: Record<IssueSeverity, string> = {
  rejected: "text-negative",
  warning: "text-warning",
};

/** 代碼與訊息都照後端回報的內容顯示，不另外翻譯。 */
function IssueItem({ issue }: { issue: QualityIssue }) {
  const location = describeIssueLocation(issue);

  return (
    <li className="flex flex-wrap gap-x-3">
      {location !== null && <span className="figure text-secondary">{location}</span>}
      <span className={`figure ${SEVERITY_CLASSES[resolveIssueSeverity(issue.code)]}`}>
        {issue.code}
      </span>
      <span className="text-secondary">{issue.message}</span>
    </li>
  );
}

type QualityReportDetailProps = {
  /** 展開按鈕的 `aria-controls` 指向這個 id。 */
  id: string;
  report: QualityReport;
};

/** 一份品質報告的明細：缺漏的區段（gaps），以及被拒絕或需要留意的資料（issues）。 */
export function QualityReportDetail({ id, report }: QualityReportDetailProps) {
  const { gaps, issues } = report;

  return (
    <div className="grid gap-4 rounded-chip bg-raised p-4 text-small md:grid-cols-2" id={id}>
      <section className="flex min-w-0 flex-col gap-2">
        <h3 className="text-muted">
          缺漏區段 <span className="figure">({formatCount(gaps.length)})</span>
        </h3>
        {gaps.length === 0 ? (
          <p className="text-muted">這份報告沒有記錄缺漏區段。</p>
        ) : (
          <ul className={LIST_CLASSES}>
            {gaps.map((gap) => (
              <GapItem gap={gap} key={`${gap.start}-${gap.end}`} />
            ))}
          </ul>
        )}
      </section>
      <section className="flex min-w-0 flex-col gap-2">
        <h3 className="text-muted">
          問題明細 <span className="figure">({formatCount(issues.length)})</span>
        </h3>
        {issues.length === 0 ? (
          <p className="text-muted">這份報告沒有記錄問題明細。</p>
        ) : (
          <ul className={LIST_CLASSES}>
            {issues.map((issue, index) => (
              // 同一根 K 線可能有多個問題，沒有可以當作 key 的唯一欄位。
              <IssueItem issue={issue} key={index} />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
