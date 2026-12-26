"use client";

import { useQueryClient } from "@tanstack/react-query";

import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import {
  BACKTEST_QUERY_KEYS,
  hasActiveBacktests,
  useBacktestOptions,
  useBacktests,
} from "@/hooks/useBacktests";
import { useMarketSymbols } from "@/hooks/useMarketData";
import { useModels } from "@/hooks/useModels";
import { toResourceView } from "@/lib/resourceView";
import type { ModelQuery } from "@/types/training";

import { BacktestForm } from "./BacktestForm";
import { BacktestJobsPanel } from "./BacktestJobsPanel";
import { describeBacktests } from "./backtests";

/** AI 過濾可以選所有登錄過的模型；能不能用在某個回測由後端在建立時檢查。 */
const ALL_MODELS_QUERY: ModelQuery = {};

/** 這一頁讀的資料。重新整理失敗時繼續顯示先前的內容，並標示沒有更新。 */
function useBacktestsPage() {
  const queryClient = useQueryClient();
  const jobsQuery = useBacktests();
  const optionsQuery = useBacktestOptions();
  const symbolsQuery = useMarketSymbols();
  const modelsQuery = useModels(ALL_MODELS_QUERY);
  const jobs = toResourceView(jobsQuery, "keep");

  const isActive = jobs.kind === "ready" && hasActiveBacktests(jobs.data);

  return {
    jobs,
    options: toResourceView(optionsQuery, "keep"),
    symbols: toResourceView(symbolsQuery, "keep"),
    models: toResourceView(modelsQuery, "keep"),
    /** 清單裡有等待中或執行中的回測，而且輪詢正常運作。 */
    isPolling: isActive && jobs.kind === "ready" && jobs.refreshError === null,
    retryJobs: () => void jobsQuery.refetch(),
    retryOptions: () => void optionsQuery.refetch(),
    retrySymbols: () => void symbolsQuery.refetch(),
    retryModels: () => void modelsQuery.refetch(),
    refreshAll: () => {
      void queryClient.invalidateQueries({ queryKey: BACKTEST_QUERY_KEYS.all });
      void symbolsQuery.refetch();
      void modelsQuery.refetch();
    },
  };
}

/**
 * 回測頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「回測跑到哪裡了、每個策略扣掉成本之後的結果如何、AI 過濾有沒有真的改善」：
 * 左邊是回測清單（每個回測並排列出各策略的摘要），右邊是建立回測的表單；完整的報告在各回測的明細頁。
 * 畫面上的每個值都來自後端 API；取不到時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function BacktestsDashboard() {
  const page = useBacktestsPage();

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={page.refreshAll} />}
        summary={describeBacktests(page.jobs)}
        title="回測 Backtests"
      />
      {/* 與其他頁面相同的 12 欄格線：回測清單 8 欄、表單 4 欄。 */}
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <BacktestJobsPanel
          className="xl:col-span-8"
          isPolling={page.isPolling}
          onRetry={page.retryJobs}
          view={page.jobs}
        />
        <BacktestForm
          className="xl:col-span-4"
          modelsView={page.models}
          onRetryModels={page.retryModels}
          onRetryOptions={page.retryOptions}
          onRetrySymbols={page.retrySymbols}
          optionsView={page.options}
          symbolsView={page.symbols}
        />
      </div>
    </div>
  );
}
