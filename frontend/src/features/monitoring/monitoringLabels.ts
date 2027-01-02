import type { ResourceView } from "@/lib/resourceView";
import type { StatusPresentation } from "@/lib/status";
import type {
  DriftPart,
  MonitoringAlert,
  MonitoringCheck,
  MonitoringOverview,
  PatternHealth,
} from "@/types/monitoring";

export const MONITORING_HREF = "/monitoring";

const CHECKS: Readonly<Record<string, { label: string; subject: string }>> = {
  paper_accounts: { label: "模擬交易有沒有照常更新", subject: "個帳戶" },
  market_feed: { label: "行情有沒有中斷或缺漏", subject: "組行情" },
  strategy_performance: { label: "策略表現有沒有變差", subject: "個帳戶" },
  observations: { label: "LLM 旁觀有沒有失敗", subject: "份旁觀" },
  pattern_health: { label: "型態有沒有變得不準", subject: "種型態" },
  model_drift: { label: "模型的輸入與分數有沒有改變", subject: "個模型" },
  model_retraining: { label: "使用中的模型是不是太久沒更新", subject: "個模型" },
};

/** 後端新增、這裡還不認得的檢查原樣顯示代碼。 */
export function describeCheck(name: string): string {
  return CHECKS[name]?.label ?? name;
}

export function describeSubjects({ name, status, subject_count: count }: MonitoringCheck): string {
  if (status === "error") {
    return "檢查沒有成功，不知道有沒有問題";
  }
  return count === 0 ? "目前沒有要檢查的" : `看了 ${count} ${CHECKS[name]?.subject ?? "項"}`;
}

export function presentCheck({
  status,
  finding_count: count,
}: MonitoringCheck): StatusPresentation {
  switch (status) {
    case "ok":
      return { label: "正常", tone: "positive" };
    case "problem":
      return { label: `${count} 個問題`, tone: "negative" };
    case "error":
      return { label: "檢查失敗", tone: "warning" };
  }
}

export const SEVERITY_PRESENTATION: Record<MonitoringAlert["severity"], StatusPresentation> = {
  critical: { label: "需要處理", tone: "negative" },
  warning: { label: "留意", tone: "warning" },
};

export const HEALTH_PRESENTATION: Record<PatternHealth["status"], StatusPresentation> = {
  holding: { label: "仍然有效", tone: "positive" },
  unclear: { label: "看不出來", tone: "neutral" },
  worse: { label: "明顯變差", tone: "warning" },
  insufficient: { label: "樣本不足", tone: "muted" },
};

export const DRIFT_PRESENTATION: Record<DriftPart["status"], StatusPresentation> = {
  stable: { label: "沒有明顯改變", tone: "neutral" },
  drifted: { label: "明顯不同", tone: "warning" },
  insufficient: { label: "資料不足", tone: "muted" },
  not_checked: { label: "沒有檢查", tone: "warning" },
};

/** 去哪裡處理這個警示；沒有對應的頁面時是 null。 */
export function alertHref({ subject_type: type, subject_id: id }: MonitoringAlert): string | null {
  switch (type) {
    case "paper_account":
      return "/paper-trading";
    case "market_series":
      return "/market";
    case "observation":
      return `/agents/observations/${encodeURIComponent(id)}`;
    case "pattern":
      return "/research";
    default:
      return null;
  }
}

/** 狀態列用的一句話。監控停了，或連不上後端時，不可以說「沒有警示」。 */
export function presentMonitoring(view: ResourceView<MonitoringOverview>): StatusPresentation {
  if (view.kind === "loading") {
    return { label: "檢查中", tone: "muted" };
  }
  if (view.kind === "error") {
    return { label: "無法取得", tone: "warning" };
  }
  const { alerts, is_stale: isStale, unacknowledged_count: count } = view.data;
  if (count > 0) {
    const isCritical = alerts.some(
      (alert) => alert.acknowledged_at === null && alert.severity === "critical",
    );
    return { label: `${count} 個警示`, tone: isCritical ? "negative" : "warning" };
  }
  if (isStale) {
    return { label: "監控已停止", tone: "warning" };
  }
  return alerts.length > 0
    ? { label: `${alerts.length} 個已看過`, tone: "neutral" }
    : { label: "沒有警示", tone: "neutral" };
}
