"use client";

import { useState } from "react";
import Link from "next/link";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { LINK_CLASSES } from "@/components/linkClasses";
import { OpenPagination, withLookahead } from "@/components/OpenPagination";
import { ResourceCard } from "@/components/ResourceCard";
import { SelectField } from "@/components/SelectField";
import { StatusBadge } from "@/components/StatusBadge";
import { useAgentRuns } from "@/hooks/useAgents";
import { formatCount } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { AgentRun, RunQuery } from "@/types/agents";

import { describeReason, OUTCOME_CODES, presentOutcome } from "./agentLabels";
import { figureColumn, textCell, timeColumn } from "./cells";
import { agentRunHref } from "./routes";

const PAGE_SIZE = 20;
const SKELETON_ROW_COUNT = 4;
const OUTCOME_OPTIONS = OUTCOME_CODES.map((code) => ({
  value: code,
  label: presentOutcome(code).label,
}));

const RUN_COLUMNS: readonly DataTableColumn<AgentRun>[] = [
  timeColumn("as_of", "Setup 成立", (run) => run.as_of),
  {
    id: "symbol",
    header: "標的",
    render: (run) => <span className="figure whitespace-nowrap text-ink">{run.symbol}</span>,
  },
  {
    id: "outcome",
    header: "結論",
    render: (run) => <StatusBadge {...presentOutcome(run.outcome)} />,
  },
  { id: "reason", header: "原因", render: (run) => textCell(describeReason(run.reason)) },
  figureColumn("total_tokens", "token", (run) => formatCount(run.total_tokens)),
  {
    id: "open",
    header: "紀錄",
    align: "right",
    isPinned: true,
    render: (run) => (
      <Link
        aria-label={`查看 ${run.symbol} ${run.setup_id} 的紀錄`}
        className={LINK_CLASSES}
        href={agentRunHref(run.id)}
      >
        查看
      </Link>
    ),
  },
];

type RunsPanelProps = {
  /** 審查或旁觀的編號。 */
  reviewSetId: string;
  /** 目前的狀態：還在進行時自動更新。 */
  status: string;
  emptyMessage: string;
  title?: string;
};

/** 每個 Setup 的結論；點「查看」看每個角色的完整報告。 */
export function RunsPanel({
  reviewSetId,
  status,
  emptyMessage,
  title = "每個 Setup 的結論",
}: RunsPanelProps) {
  const [outcome, setOutcome] = useState("");
  const [offset, setOffset] = useState(0);
  const runQuery: RunQuery = {
    ...(outcome === "" ? {} : { outcome }),
    limit: withLookahead(PAGE_SIZE),
    offset,
  };
  const query = useAgentRuns(reviewSetId, runQuery, status);
  const changeOutcome = (next: string) => {
    setOutcome(next);
    setOffset(0);
  };

  return (
    <ResourceCard
      errorTitle="無法取得每個 Setup 的結論"
      onRetry={() => void query.refetch()}
      title={title}
      view={toResourceView(query, "keep")}
    >
      {(runs) => (
        <>
          <div className="w-full max-w-60 px-card pb-4">
            <SelectField
              emptyLabel="全部"
              label="結論"
              onChange={changeOutcome}
              options={OUTCOME_OPTIONS}
              value={outcome}
            />
          </div>
          <DataTable
            columns={RUN_COLUMNS}
            emptyMessage={outcome === "" ? emptyMessage : "沒有這種結論的 Setup。"}
            getRowKey={(run) => run.id}
            label={title}
            minWidthClass="min-w-180"
            rows={runs === null ? null : runs.slice(0, PAGE_SIZE)}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {runs !== null && (
            <OpenPagination
              fetchedCount={runs.length}
              isUpdating={query.isPlaceholderData}
              offset={offset}
              onChange={setOffset}
              pageSize={PAGE_SIZE}
            />
          )}
        </>
      )}
    </ResourceCard>
  );
}
