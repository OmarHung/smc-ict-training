import { StatusBadge } from "@/components/StatusBadge";
import type { MonitoringOverview } from "@/types/monitoring";

import { describeCheck, describeSubjects, presentCheck } from "./monitoringLabels";

const SECONDS_PER_MINUTE = 60;

/** 每一項檢查最近一次的結果。正常的也列出來，才知道有在看什麼。 */
export function ChecksList({ overview }: { overview: MonitoringOverview | null }) {
  if (overview === null) {
    return <p className="px-card pb-card text-muted">正在讀取…</p>;
  }
  const minutes = Math.round(overview.interval_seconds / SECONDS_PER_MINUTE);

  return (
    <>
      <p className="px-card pb-4 text-secondary">
        每 {minutes} 分鐘檢查一次。監控只會提醒，不會自動停止帳戶或改變策略。
      </p>
      <ul aria-label="檢查項目">
        {overview.checks.map((check) => (
          <li
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-rule px-card py-3"
            key={check.name}
          >
            <span>
              {describeCheck(check.name)}
              <span className="block text-small text-muted">{describeSubjects(check)}</span>
            </span>
            <StatusBadge {...presentCheck(check)} />
          </li>
        ))}
      </ul>
      <p className="border-t border-rule px-card py-4 text-small text-muted">
        策略表現的條件是事先訂好的：滿 {overview.review_trades}{" "}
        筆時看一次平均，不是正的就建議停用；滿 20 筆之後，虧損大到不太像運氣才會提早提醒。
      </p>
    </>
  );
}
