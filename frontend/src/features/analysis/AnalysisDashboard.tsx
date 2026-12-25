"use client";

import { useQueryClient } from "@tanstack/react-query";

import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import {
  ANALYSIS_QUERY_KEYS,
  hasActiveAnalysisRuns,
  useAnalysisRuns,
  useRefreshWhenAnalysisSettles,
} from "@/hooks/useAnalysisRuns";
import { useMarketSymbols } from "@/hooks/useMarketData";
import { toResourceView } from "@/lib/resourceView";

import { AnalysisForm } from "./AnalysisForm";
import { describeAnalysisRuns } from "./analysisRuns";
import { AnalysisRunsPanel } from "./AnalysisRunsPanel";
import { SnapshotPanel } from "./SnapshotPanel";

/**
 * SMC / ICT 分析頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「現在各時間框架的狀態是什麼、分析跑到哪裡了」，
 * 所以快照排在最前面，旁邊是建立分析的表單，接著是分析紀錄。
 * 畫面上的每個值都來自後端 API；取不到時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function AnalysisDashboard() {
  const queryClient = useQueryClient();
  const runsQuery = useAnalysisRuns();
  const symbolsQuery = useMarketSymbols();
  // 重新整理失敗時繼續顯示先前的內容，並標示沒有更新。
  const runs = toResourceView(runsQuery, "keep");
  const symbols = toResourceView(symbolsQuery, "keep");

  const isAnalysisActive = runs.kind === "ready" && hasActiveAnalysisRuns(runs.data);
  useRefreshWhenAnalysisSettles(isAnalysisActive);

  const refreshAll = () => {
    void runsQuery.refetch();
    void symbolsQuery.refetch();
    void queryClient.invalidateQueries({ queryKey: ANALYSIS_QUERY_KEYS.snapshots });
  };
  const retrySymbols = () => void symbolsQuery.refetch();

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={refreshAll} />}
        summary={describeAnalysisRuns(runs)}
        title="SMC / ICT 分析 Analysis"
      />
      {/* 與其他頁面相同的 12 欄格線：快照 8 欄、表單 4 欄。 */}
      <div className="grid grid-cols-1 gap-gutter xl:grid-cols-12">
        <SnapshotPanel
          className="xl:col-span-8"
          onRetrySymbols={retrySymbols}
          symbolsView={symbols}
        />
        <AnalysisForm
          className="xl:col-span-4"
          onRetrySymbols={retrySymbols}
          symbolsView={symbols}
        />
      </div>
      <AnalysisRunsPanel
        isPolling={isAnalysisActive && runs.refreshError === null}
        onRetry={() => void runsQuery.refetch()}
        view={runs}
      />
    </div>
  );
}
