"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { Pagination } from "@/components/Pagination";
import { ResourceCard } from "@/components/ResourceCard";
import { timeColumn } from "@/features/agents/cells";
import { useResolvedAlerts } from "@/hooks/useMonitoring";
import { toResourceView } from "@/lib/resourceView";
import { RESOLVED_PAGE_SIZE } from "@/services/monitoringApi";
import type { MonitoringAlert } from "@/types/monitoring";

const COLUMNS: readonly DataTableColumn<MonitoringAlert>[] = [
  { id: "message", header: "問題", render: (alert) => alert.message },
  timeColumn("first_seen", "開始", (alert) => alert.first_seen_at),
  timeColumn("resolved", "恢復", (alert) => alert.resolved_at ?? alert.last_seen_at),
];

export function ResolvedAlerts() {
  const [offset, setOffset] = useState(0);
  const query = useResolvedAlerts(offset);

  return (
    <ResourceCard
      errorTitle="無法取得已恢復的警示"
      onRetry={() => void query.refetch()}
      title="已恢復"
      view={toResourceView(query, "keep")}
    >
      {(page) => (
        <>
          <DataTable
            columns={COLUMNS}
            emptyMessage="還沒有恢復過的警示。"
            getRowKey={(alert) => alert.id}
            label="已恢復的警示"
            minWidthClass="min-w-160"
            rows={page?.data ?? null}
            skeletonRowCount={2}
          />
          {page !== null && page.meta.total > RESOLVED_PAGE_SIZE && (
            <Pagination
              isUpdating={query.isPlaceholderData}
              meta={page.meta}
              onChange={setOffset}
              pageSize={RESOLVED_PAGE_SIZE}
              rowCount={page.data.length}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
