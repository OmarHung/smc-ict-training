"use client";

import Link from "next/link";

import { StatusBadge } from "@/components/StatusBadge";
import { useMonitoring } from "@/hooks/useMonitoring";
import { toResourceView } from "@/lib/resourceView";

import { MONITORING_HREF, presentMonitoring } from "./monitoringLabels";

/** 每一頁狀態列上的警示數量，點了到監控頁。 */
export function MonitoringBadge() {
  const view = toResourceView(useMonitoring(), "discard");

  return (
    <Link className="rounded-chip hover:brightness-125" href={MONITORING_HREF}>
      <StatusBadge {...presentMonitoring(view)} />
    </Link>
  );
}
