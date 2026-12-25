"use client";

import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import {
  useCapabilities,
  useCoverage,
  useMarketSymbols,
  useQualityReports,
} from "@/hooks/useMarketData";
import { hasActiveSyncJobs, useRefreshWhenSyncSettles, useSyncJobs } from "@/hooks/useSyncJobs";
import { toResourceView } from "@/lib/resourceView";

import { CapabilitiesPanel } from "./CapabilitiesPanel";
import { describeMarketData } from "./coverage";
import { CoveragePanel } from "./CoveragePanel";
import { QualityReportsPanel } from "./QualityReportsPanel";
import { SymbolsPanel } from "./SymbolsPanel";
import { SyncForm } from "./SyncForm";
import { SyncJobsPanel } from "./SyncJobsPanel";

/** 這一頁用到的所有查詢，以及一次全部重新取得的操作。 */
function useMarketQueries() {
  const coverage = useCoverage();
  const quality = useQualityReports();
  const syncJobs = useSyncJobs();
  const symbols = useMarketSymbols();
  const capabilities = useCapabilities();

  const refreshAll = () => {
    for (const query of [coverage, quality, syncJobs, symbols, capabilities]) {
      void query.refetch();
    }
  };

  return { coverage, quality, syncJobs, symbols, capabilities, refreshAll };
}

/**
 * 資料收集頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「手上有哪些資料、乾不乾淨、現在有什麼在同步」，
 * 所以覆蓋範圍排在最前面，旁邊是建立同步工作的表單，接著是工作清單與品質報告。
 * 畫面上的每個值都來自後端 API；取不到時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function MarketDataDashboard() {
  const queries = useMarketQueries();
  // 這些清單只在同步工作完成時才會改變：更新失敗就繼續顯示先前的內容，並標示沒有更新。
  const coverage = toResourceView(queries.coverage, "keep");
  const syncJobs = toResourceView(queries.syncJobs, "keep");
  const symbols = toResourceView(queries.symbols, "keep");

  const isSyncActive = syncJobs.kind === "ready" && hasActiveSyncJobs(syncJobs.data);
  useRefreshWhenSyncSettles(isSyncActive);

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={queries.refreshAll} />}
        summary={describeMarketData(coverage)}
        title="資料收集 Collection"
      />
      {/* 與總覽頁相同的 12 欄格線：覆蓋範圍 8 欄、表單 4 欄。 */}
      <div className="grid grid-cols-1 gap-gutter xl:grid-cols-12">
        <CoveragePanel
          className="xl:col-span-8"
          onRetry={() => void queries.coverage.refetch()}
          view={coverage}
        />
        <SyncForm
          className="xl:col-span-4"
          onRetrySymbols={() => void queries.symbols.refetch()}
          symbolsView={symbols}
        />
      </div>
      <SyncJobsPanel
        isPolling={isSyncActive && syncJobs.refreshError === null}
        onRetry={() => void queries.syncJobs.refetch()}
        view={syncJobs}
      />
      <QualityReportsPanel
        onRetry={() => void queries.quality.refetch()}
        view={toResourceView(queries.quality, "keep")}
      />
      <SymbolsPanel onRetry={() => void queries.symbols.refetch()} view={symbols} />
      <CapabilitiesPanel
        onRetry={() => void queries.capabilities.refetch()}
        view={toResourceView(queries.capabilities, "keep")}
      />
    </div>
  );
}
