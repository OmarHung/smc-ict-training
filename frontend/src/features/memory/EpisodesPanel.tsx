"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { OpenPagination, withLookahead } from "@/components/OpenPagination";
import { ResourceCard } from "@/components/ResourceCard";
import { SelectField } from "@/components/SelectField";
import { figureColumn, NameCell, textCell } from "@/features/agents/cells";
import { episodeHref } from "@/features/agents/routes";
import { formatOptionalR } from "@/features/backtesting/backtestFormat";
import { useBacktestOptions } from "@/hooks/useBacktests";
import { useEpisodes } from "@/hooks/useMemory";
import { formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { describeDirection } from "@/lib/setupLabels";
import type { MemoryEpisode } from "@/types/memory";

import {
  describeEpisodeDecision,
  describeEpisodeOutcome,
  describeOrigin,
  ORIGIN_OPTIONS,
} from "./memoryLabels";

const PAGE_SIZE = 20;
const SKELETON_ROW_COUNT = 4;

const COLUMNS: readonly DataTableColumn<MemoryEpisode>[] = [
  {
    id: "setup",
    header: "案例",
    render: (episode) => (
      <NameCell
        href={episodeHref(episode.id)}
        name={`${episode.symbol} ${episode.definition}`}
        note={`${formatUtcMinute(episode.decision_at)} · ${describeDirection(episode.direction)} · ${describeOrigin(episode.origin)}`}
      />
    ),
  },
  {
    id: "decision",
    header: "當時的決定",
    render: (episode) => textCell(describeEpisodeDecision(episode)),
  },
  {
    id: "outcome",
    header: "後來的結果",
    render: (episode) => textCell(describeEpisodeOutcome(episode)),
  },
  figureColumn("net_r", "R（扣除成本）", (episode) => formatOptionalR(episode.net_r)),
];

/** 案例清單，可以依來源與型態篩選。 */
export function EpisodesPanel() {
  const [origin, setOrigin] = useState("");
  const [definition, setDefinition] = useState("");
  const [offset, setOffset] = useState(0);
  const definitions = useBacktestOptions().data?.definitions ?? [];
  const query = useEpisodes({
    ...(origin === "" ? {} : { origin }),
    ...(definition === "" ? {} : { definition }),
    limit: withLookahead(PAGE_SIZE),
    offset,
  });
  const isFiltered = origin !== "" || definition !== "";
  /** 換了篩選就回到第一頁。 */
  const filterWith = (apply: (value: string) => void) => (value: string) => {
    apply(value);
    setOffset(0);
  };

  return (
    <ResourceCard
      errorTitle="無法取得案例"
      onRetry={() => void query.refetch()}
      title="案例"
      view={toResourceView(query, "keep")}
    >
      {(episodes) => (
        <>
          <p className="px-card pb-4 text-secondary">
            每一次決定和後來的結果。LLM 判斷時可以查閱過去的案例，但查不到當時還沒有結果的。
          </p>
          <div className="grid max-w-160 grid-cols-1 gap-4 px-card pb-4 sm:grid-cols-2">
            <SelectField
              emptyLabel="全部"
              label="來源"
              onChange={filterWith(setOrigin)}
              options={ORIGIN_OPTIONS}
              value={origin}
            />
            <SelectField
              emptyLabel="全部"
              label="型態"
              onChange={filterWith(setDefinition)}
              options={definitions.map(({ name }) => ({ value: name, label: name }))}
              value={definition}
            />
          </div>
          <DataTable
            columns={COLUMNS}
            emptyMessage={
              isFiltered
                ? "沒有符合的案例。"
                : "還沒有任何案例。模擬交易出場或審查的結果確定之後，會自動記下來。"
            }
            getRowKey={(episode) => episode.id}
            label="案例"
            minWidthClass="min-w-160"
            rows={episodes === null ? null : episodes.slice(0, PAGE_SIZE)}
            skeletonRowCount={SKELETON_ROW_COUNT}
          />
          {episodes !== null && (
            <OpenPagination
              fetchedCount={episodes.length}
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
