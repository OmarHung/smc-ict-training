"use client";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { useRetryBacktest } from "@/hooks/useRetryBacktest";
import { toApiError } from "@/services/apiError";
import type { BacktestDetail } from "@/types/backtest";

import { describeProgress } from "./backtestDetailState";
import { canRetryBacktest, describeRetryAction } from "./backtests";

type RetryProps = {
  job: Pick<BacktestDetail, "id" | "status">;
};

/**
 * 還沒有成功的回測可以再執行一次（失敗的重新執行，等待中 / 執行中的重新派送）。
 * 後端拒絕時原樣顯示它回報的錯誤；有請求在路上時不能再按。
 */
function RetryAction({ job }: RetryProps) {
  const { mutate, isPending, isError, error } = useRetryBacktest();
  const labels = describeRetryAction(job);

  return (
    <>
      <div>
        <Button disabled={isPending} onClick={() => mutate(job.id)}>
          {isPending ? labels.busy : labels.idle}
        </Button>
      </div>
      {isError && <SubmitError error={toApiError(error)} title="重新執行失敗" />}
    </>
  );
}

type BacktestProgressProps = {
  job: BacktestDetail;
  /** 回測還在等待或執行，而且輪詢正常運作。 */
  isPolling: boolean;
};

/**
 * 回測還沒有結果時的說明：等待中、執行到哪個階段，或是失敗的原因。
 * 這裡沒有任何績效數字或圖表——沒有結果就是沒有，不放佔位的數值。
 */
export function BacktestProgress({ job, isPolling }: BacktestProgressProps) {
  return (
    <Card
      aside={isPolling ? <StatusBadge label="自動更新中" tone="warning" /> : undefined}
      isBusy={isPolling}
      title="回測結果 Results"
    >
      <div className="flex flex-col gap-4 px-card pb-card">
        <p className="text-secondary" role="status">
          {describeProgress(job)}
        </p>
        {job.error_message !== null && (
          <p className="rounded-chip bg-negative-bg px-3 py-2 text-small break-words text-negative">
            {job.error_message}
          </p>
        )}
        {canRetryBacktest(job) && <RetryAction job={job} />}
      </div>
    </Card>
  );
}
