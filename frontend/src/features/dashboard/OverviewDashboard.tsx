"use client";

import { useHealth } from "@/hooks/useHealth";
import { useSystemInfo } from "@/hooks/useSystemInfo";
import { toResourceView } from "@/lib/resourceView";

import { ConfigurationPanel } from "./ConfigurationPanel";
import { HealthPanel } from "./HealthPanel";
import { describeOverview, resolveFreshness } from "./healthSummary";
import { ModulesPanel } from "./ModulesPanel";
import { OverviewHeader } from "./OverviewHeader";

/**
 * 總覽頁的資料來源與版面。
 *
 * 這一頁要回答的問題是「平台現在能不能用、哪個元件有問題」，
 * 所以 System Health 佔最大的區塊並排在最前面。
 * 畫面上的每個值都來自後端 API；連不上時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function OverviewDashboard() {
  const healthQuery = useHealth();
  const systemInfoQuery = useSystemInfo();
  // Health 是即時狀態，連不上就不沿用舊結果；設定很少變動，可以繼續顯示上一次的內容。
  const health = toResourceView(healthQuery, "discard");
  const systemInfo = toResourceView(systemInfoQuery, "keep");

  const handleRefreshHealth = () => void healthQuery.refetch();
  const handleRefreshSystemInfo = () => void systemInfoQuery.refetch();
  const handleRefreshAll = () => {
    handleRefreshHealth();
    handleRefreshSystemInfo();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <OverviewHeader
        freshness={resolveFreshness(health)}
        onRefresh={handleRefreshAll}
        summary={describeOverview(health)}
      />
      {/*
        12 欄、欄距 24px。視窗 1440px 時：1440 − 側邊欄 240 − 左右留白 64 = 1136px，
        8 欄 749px + 欄距 24px + 4 欄 363px = 1136px，兩張卡片貼齊內容區的左右邊。
      */}
      <div className="grid grid-cols-1 gap-gutter xl:grid-cols-12">
        <HealthPanel className="xl:col-span-8" onRetry={handleRefreshHealth} view={health} />
        <ConfigurationPanel
          className="xl:col-span-4"
          onRetry={handleRefreshSystemInfo}
          view={systemInfo}
        />
      </div>
      <ModulesPanel onRetry={handleRefreshSystemInfo} view={systemInfo} />
    </div>
  );
}
