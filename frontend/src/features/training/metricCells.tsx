import type { ReactNode } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE } from "@/lib/format";
import type { StatusPresentation } from "@/lib/status";

/** 評估報告的表格共用的儲存格。 */

/** 數字：等寬字型、不換行。 */
export function renderFigure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

/** 名稱類的文字（切分、目標、來源）。 */
export function renderLabel(text: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{text}</span>;
}

/** 與基準比較的結論；報告沒有結論時顯示破折號，不替它下結論。 */
export function renderVerdict(verdict: StatusPresentation | null): ReactNode {
  return verdict === null ? (
    <span className="text-muted">{EMPTY_VALUE}</span>
  ) : (
    <StatusBadge {...verdict} />
  );
}

type NoDataProps = {
  children: string;
};

/** 報告裡缺少某一段時的說明：直接說沒有資料，不填入任何數字。 */
export function NoData({ children }: NoDataProps) {
  return <p className="px-card text-muted">{children}</p>;
}
