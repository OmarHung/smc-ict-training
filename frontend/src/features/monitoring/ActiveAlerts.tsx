"use client";

import Link from "next/link";

import { Button } from "@/components/Button";
import { LINK_CLASSES } from "@/components/linkClasses";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { useAcknowledgeAlert } from "@/hooks/useMonitoring";
import { formatUtcMinute } from "@/lib/format";
import { toApiError } from "@/services/apiError";
import type { MonitoringAlert, MonitoringOverview } from "@/types/monitoring";

import { alertHref, SEVERITY_PRESENTATION } from "./monitoringLabels";

function AlertItem({ alert }: { alert: MonitoringAlert }) {
  const mutation = useAcknowledgeAlert();
  const href = alertHref(alert);
  const isSeen = alert.acknowledged_at !== null;

  return (
    <li className="flex flex-col gap-2 border-t border-rule px-card py-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusBadge {...SEVERITY_PRESENTATION[alert.severity]} />
        <span className="figure text-small text-muted">
          從 {formatUtcMinute(alert.first_seen_at)} 開始
        </span>
        {isSeen && <span className="text-small text-muted">已看過</span>}
      </div>
      <p className={`break-words ${isSeen ? "text-secondary" : "text-ink"}`}>{alert.message}</p>
      <div className="flex flex-wrap items-center gap-6">
        {href !== null && (
          <Link className={LINK_CLASSES} href={href}>
            前往查看
          </Link>
        )}
        {!isSeen && (
          <Button
            aria-label={`看過了：${alert.message}`}
            disabled={mutation.isPending}
            onClick={() => mutation.mutate(alert.id)}
            variant="text"
          >
            看過了
          </Button>
        )}
      </div>
      {mutation.error !== null && (
        <SubmitError error={toApiError(mutation.error)} title="沒有標示成功" />
      )}
    </li>
  );
}

function describeEmpty({ is_stale: isStale }: MonitoringOverview): string {
  return isStale
    ? "沒有記錄到警示，但監控目前沒有在跑，所以不能確定真的沒有問題。"
    : "目前沒有問題。";
}

export function ActiveAlerts({ overview }: { overview: MonitoringOverview | null }) {
  if (overview === null) {
    return <p className="px-card pb-card text-muted">正在讀取…</p>;
  }
  if (overview.alerts.length === 0) {
    return <p className="px-card pb-card text-secondary">{describeEmpty(overview)}</p>;
  }
  return (
    <ul aria-label="進行中的警示">
      {overview.alerts.map((alert) => (
        <AlertItem alert={alert} key={alert.id} />
      ))}
    </ul>
  );
}
