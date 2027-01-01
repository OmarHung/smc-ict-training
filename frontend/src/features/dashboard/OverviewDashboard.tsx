"use client";

import Link from "next/link";

import { Card } from "@/components/Card";
import { LINK_CLASSES } from "@/components/linkClasses";
import { OBSERVATIONS_HREF, observationHref } from "@/features/agents/routes";
import { PAPER_TRADING_HREF } from "@/features/paperTrading/routes";
import { useObservations } from "@/hooks/useAgents";
import { useHealth } from "@/hooks/useHealth";
import { useSystemInfo } from "@/hooks/useSystemInfo";
import { formatCount } from "@/lib/format";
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
 * 常用操作在上方，System Health 與設定保留各自的查詢狀態。
 * 畫面上的每個值都來自後端 API；連不上時各區塊顯示自己的錯誤狀態，不填入任何預設值。
 */
export function OverviewDashboard() {
  const healthQuery = useHealth();
  const systemInfoQuery = useSystemInfo();
  const observationsQuery = useObservations();
  const latest = observationsQuery.data?.find(({ status }) => status === "observing");
  const recorded = latest?.setup_count ?? 0;
  const progress = recorded === 0
    ? "正在等待第一個符合策略的訊號。"
    : `${formatCount(recorded)} 筆已記錄，可查看逐筆結果。`;
  const observationNote = latest
    ? latest.error_message ?? progress
    : "查看進度、判斷理由，或開始新的旁觀。";
  // Health 是即時狀態，連不上就不沿用舊結果；設定很少變動，可以繼續顯示上一次的內容。
  const health = toResourceView(healthQuery, "discard");
  const systemInfo = toResourceView(systemInfoQuery, "keep");

  const handleRefreshHealth = () => void healthQuery.refetch();
  const handleRefreshSystemInfo = () => void systemInfoQuery.refetch();
  const handleRefreshAll = () => {
    handleRefreshHealth();
    handleRefreshSystemInfo();
    void observationsQuery.refetch();
  };

  return (
    <div className="flex flex-col gap-gutter">
      <OverviewHeader
        freshness={resolveFreshness(health)}
        onRefresh={handleRefreshAll}
        summary={describeOverview(health)}
      />
      <Card title="常用操作">
        <div className="grid gap-3 px-card pb-card md:grid-cols-3">
          <div className="rounded-chip border border-border px-4 py-3">
            <Link
              className={`font-medium ${LINK_CLASSES}`}
              href={latest ? observationHref(latest.id) : OBSERVATIONS_HREF}
            >
              {latest ? "查看目前的 AI 旁觀" : "開啟 AI 旁觀"}
            </Link>
            <p className="mt-1 text-small break-words text-muted">
              {observationsQuery.isError
                ? "暫時無法更新旁觀進度，仍可開啟紀錄。"
                : observationNote}
            </p>
          </div>
          <div className="rounded-chip border border-border px-4 py-3">
            <Link className={`font-medium ${LINK_CLASSES}`} href={PAPER_TRADING_HREF}>
              查看模擬帳戶
            </Link>
            <p className="mt-1 text-small text-muted">看純規則策略的訊號、掛單與成交。</p>
          </div>
          <div className="rounded-chip border border-border px-4 py-3">
            <Link className={`font-medium ${LINK_CLASSES}`} href="/market/chart">
              查看 K 線圖
            </Link>
            <p className="mt-1 text-small text-muted">選商品與時間框架，查看市場型態。</p>
          </div>
        </div>
      </Card>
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
