import { Button } from "@/components/Button";
import { RefreshIcon } from "@/components/icons";
import { formatUtcDateTime, formatUtcTime } from "@/lib/format";

import type { Freshness } from "./healthSummary";

type OverviewHeaderProps = {
  /** 標題下方的一句結論，例如「4 個元件中有 1 個異常：worker。」 */
  summary: string;
  freshness: Freshness | null;
  onRefresh: () => void;
};

/** 總覽頁的標題列：頁面名稱、目前的結論、資料時間，以及手動重新檢查。 */
export function OverviewHeader({ summary, freshness, onRefresh }: OverviewHeaderProps) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className="text-title font-semibold">總覽 Overview</h1>
        <p aria-live="polite" className="text-secondary">
          {summary}
        </p>
      </div>
      <div className="flex items-center gap-4">
        {freshness !== null && (
          <p className="text-small whitespace-nowrap text-muted">
            {freshness.label}{" "}
            <span className="figure text-secondary" title={formatUtcDateTime(freshness.at)}>
              {formatUtcTime(freshness.at)}
            </span>
          </p>
        )}
        <Button onClick={onRefresh}>
          <RefreshIcon className="flex-none" />
          重新檢查
        </Button>
      </div>
    </div>
  );
}
