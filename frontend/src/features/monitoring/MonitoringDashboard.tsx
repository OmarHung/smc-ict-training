"use client";

import { PageHeader } from "@/components/PageHeader";
import { RefreshButton } from "@/components/RefreshButton";
import { ResourceCard } from "@/components/ResourceCard";
import { useMonitoring } from "@/hooks/useMonitoring";
import { formatUtcMinute } from "@/lib/format";
import { toResourceView, type ResourceView } from "@/lib/resourceView";
import type { MonitoringOverview } from "@/types/monitoring";

import { ActiveAlerts } from "./ActiveAlerts";
import { ChecksList } from "./ChecksList";
import { ModelDriftCard } from "./ModelDriftCard";
import { NotificationsCard } from "./NotificationsCard";
import { PatternHealthCard } from "./PatternHealthCard";
import { ResolvedAlerts } from "./ResolvedAlerts";

function describeOverview(view: ResourceView<MonitoringOverview>): string {
  if (view.kind === "loading") {
    return "正在讀取監控…";
  }
  if (view.kind === "error") {
    return "目前無法取得監控的結果。";
  }
  const { checked_at: checkedAt } = view.data;
  return checkedAt === null ? "還沒有檢查過。" : `最近一次檢查：${formatUtcMinute(checkedAt)}`;
}

/** 監控本身停了比任何警示都重要：這時的畫面不能當成現況。 */
function StaleMonitoringNotice() {
  return (
    <p className="rounded-card bg-warning-bg px-card py-4 text-warning" role="alert">
      監控沒有在跑，下面的內容不是現在的狀況。請確認 worker 與 scheduler 都有啟動；
      電腦剛從睡眠恢復時，等幾分鐘就會繼續。
    </p>
  );
}

/** 監控：模擬交易、行情與策略表現有沒有問題。 */
export function MonitoringDashboard() {
  const query = useMonitoring();
  const view = toResourceView(query, "keep");
  const retry = () => void query.refetch();
  const overview = view.kind === "ready" ? view.data : null;

  return (
    <div className="flex flex-col gap-gutter">
      <PageHeader
        actions={<RefreshButton onClick={retry} />}
        summary={describeOverview(view)}
        title="監控 Monitoring"
      />
      {overview?.is_stale === true && <StaleMonitoringNotice />}
      <div className="grid grid-cols-1 items-start gap-gutter xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-7">
          <ResourceCard errorTitle="無法取得警示" onRetry={retry} title="進行中的警示" view={view}>
            {(data) => <ActiveAlerts overview={data} />}
          </ResourceCard>
          <PatternHealthCard />
          <ModelDriftCard />
          <ResolvedAlerts />
        </div>
        <div className="flex min-w-0 flex-col gap-gutter xl:col-span-5">
          <ResourceCard errorTitle="無法取得檢查項目" onRetry={retry} title="檢查項目" view={view}>
            {(data) => <ChecksList overview={data} />}
          </ResourceCard>
          {overview !== null && <NotificationsCard isEnabled={overview.notifications_enabled} />}
        </div>
      </div>
    </div>
  );
}
