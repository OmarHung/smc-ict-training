"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";

import { Card } from "@/components/Card";
import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { ResourceCard } from "@/components/ResourceCard";
import { StatusBadge } from "@/components/StatusBadge";
import {
  BACKTEST_QUERY_KEYS,
  isBacktestActive,
  useBacktest,
  useBacktestOptions,
} from "@/hooks/useBacktests";
import { toResourceView } from "@/lib/resourceView";
import { BACKTEST_JOB_STATUS_PRESENTATION } from "@/lib/status";
import type { ApiError } from "@/services/apiError";

import { describeBacktestState, isBacktestMissing } from "./backtestDetailState";
import { BacktestOverview } from "./BacktestOverview";
import { BacktestResults } from "./BacktestResults";
import { BACKTESTS_HREF } from "./backtests";

const TITLE = "回測明細 Backtest";

const LINK =
  "whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink";

/** 回到回測清單。 */
function BackLink() {
  return (
    <Link className={LINK} href={BACKTESTS_HREF}>
      返回回測清單
    </Link>
  );
}

type NotFoundProps = {
  jobId: string;
  error: ApiError;
};

/** 後端沒有這個回測：直接說找不到並附上後端的訊息，不顯示任何回測的內容。 */
function BacktestNotFound({ jobId, error }: NotFoundProps) {
  return (
    <Card title="找不到這個回測">
      <div className="flex flex-col items-start gap-3 px-card pb-card">
        <p className="text-secondary" role="status">
          後端沒有編號 <span className="figure break-all">{jobId}</span> 的回測，請確認網址是否正確。
        </p>
        <p className="figure text-small break-words text-muted">
          {error.message}（{error.code} · HTTP {error.status}）
        </p>
        <BackLink />
      </div>
    </Card>
  );
}

/** 這一頁讀的資料：回測的明細（還在進行時會輪詢），以及分組績效可以切換的維度。 */
function useBacktestDetailPage(jobId: string) {
  const queryClient = useQueryClient();
  const query = useBacktest(jobId);
  const optionsQuery = useBacktestOptions();
  const view = toResourceView(query, "keep");
  const isActive = view.kind === "ready" && isBacktestActive(view.data);

  return {
    view,
    job: view.kind === "ready" ? view.data : null,
    dimensions: optionsQuery.data?.dimensions ?? null,
    /** 回測還在等待或執行，而且輪詢正常運作。 */
    isPolling: isActive && view.kind === "ready" && view.refreshError === null,
    retry: () => void query.refetch(),
    refresh: () => {
      void queryClient.invalidateQueries({ queryKey: BACKTEST_QUERY_KEYS.detail(jobId) });
      void queryClient.invalidateQueries({ queryKey: BACKTEST_QUERY_KEYS.results(jobId) });
    },
  };
}

/**
 * 一個回測的完整內容，可以直接用網址連到（`/backtests/{id}`）。
 *
 * 這一頁要回答的問題是「這個回測用什麼設定、什麼資料跑的，結果能不能相信」：
 * 最上面是工作、設定、使用的資料與資料的提醒；有結果之後是所有策略的比較，
 * 再往下是選到的那個策略的績效報告、權益曲線、交易明細與分組績效。
 * 畫面上的每個值都來自後端 API；還沒有結果時只說明狀態，不放任何數字。
 */
export function BacktestDetail({ jobId }: { jobId: string }) {
  const page = useBacktestDetailPage(jobId);
  const { view, job } = page;

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={
          <>
            <BackLink />
            <RefreshButton onClick={page.refresh} />
          </>
        }
        summary={describeBacktestState(view)}
        title={job === null ? TITLE : `回測 ${job.name}`}
      />
      {view.kind === "error" && isBacktestMissing(view) ? (
        <BacktestNotFound error={view.error} jobId={jobId} />
      ) : (
        <ResourceCard
          aside={(data) => <StatusBadge {...BACKTEST_JOB_STATUS_PRESENTATION[data.status]} />}
          errorTitle="無法取得這個回測"
          onRetry={page.retry}
          title="回測工作 Backtest"
          view={view}
        >
          {(data) =>
            data === null ? (
              <p className="px-card pb-card text-muted" role="status">
                正在讀取回測…
              </p>
            ) : (
              <BacktestOverview job={data} />
            )
          }
        </ResourceCard>
      )}
      {job !== null && (
        <BacktestResults dimensions={page.dimensions} isPolling={page.isPolling} job={job} />
      )}
    </div>
  );
}
