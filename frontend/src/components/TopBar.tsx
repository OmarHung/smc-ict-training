"use client";

import { MonitoringBadge } from "@/features/monitoring/MonitoringBadge";
import { useHealth } from "@/hooks/useHealth";
import { useSystemInfo } from "@/hooks/useSystemInfo";
import { resolveBuildInfo } from "@/lib/buildInfo";
import { toResourceView } from "@/lib/resourceView";
import { resolveSystemStatus } from "@/lib/status";

import { resolveLiveTradingState } from "./LiveTradingFlag";
import { MobileNav } from "./MobileNav";
import { TopBarView } from "./TopBarView";

/** 訂閱 health 與 system info，把結果交給 TopBarView 呈現。 */
export function TopBar() {
  const health = toResourceView(useHealth(), "discard");
  const systemInfo = toResourceView(useSystemInfo(), "keep");
  const { environment, version } = resolveBuildInfo(systemInfo, health);

  return (
    <TopBarView
      alerts={<MonitoringBadge />}
      environment={environment}
      liveTrading={resolveLiveTradingState(systemInfo)}
      mobileNav={<MobileNav />}
      systemStatus={resolveSystemStatus(health)}
      version={version}
    />
  );
}
