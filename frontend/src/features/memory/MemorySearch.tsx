"use client";

import { useState } from "react";
import Link from "next/link";

import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { FactList } from "@/components/FactList";
import { LINK_CLASSES } from "@/components/linkClasses";
import { SearchForm } from "@/components/SearchForm";
import { episodeHref } from "@/features/agents/routes";
import { formatOptionalCount, formatOptionalR } from "@/features/backtesting/backtestFormat";
import { useMemorySearch } from "@/hooks/useMemory";
import { formatCount, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { describeDirection } from "@/lib/setupLabels";
import type { MemoryHit, MemorySearchResult } from "@/types/memory";

import { describeEpisodeDecision, describeEpisodeOutcome } from "./memoryLabels";

/** 檢索結果的編號帶有前綴，去掉之後才是案例的編號。 */
const MEMORY_ID_PREFIX = "mem-";

export function toEpisodeId(memoryId: string): string {
  return memoryId.startsWith(MEMORY_ID_PREFIX) ? memoryId.slice(MEMORY_ID_PREFIX.length) : memoryId;
}

function Hit({ hit }: { hit: MemoryHit }) {
  const { origin, outcome } = hit;
  return (
    <li className="flex flex-col gap-1 border-t border-rule px-card py-3">
      <Link className={`figure ${LINK_CLASSES}`} href={episodeHref(toEpisodeId(hit.memory_id))}>
        {hit.instrument} {hit.setup_type}
      </Link>
      <p className="text-small text-secondary">
        {formatUtcMinute(hit.decision_at)} · {describeDirection(hit.direction)} ·{" "}
        {describeEpisodeDecision(hit)}
        {outcome !== null && ` → ${describeEpisodeOutcome({ origin, outcome })}`}
        <span className="figure"> {formatOptionalR(hit.net_r)}</span>
      </p>
    </li>
  );
}

function Results({ result }: { result: MemorySearchResult }) {
  const { summary, episodes } = result;
  if (episodes.length === 0) {
    return (
      <p className="px-card pb-card text-muted" role="status">
        沒有找到相關的案例。
      </p>
    );
  }
  const facts = [
    { label: "符合的案例", value: formatCount(summary.matched_count) },
    { label: "有完整結果的交易", value: formatOptionalCount(summary.resolved_trades) },
    { label: "賺錢的", value: formatOptionalCount(summary.wins) },
    { label: "平均 R（扣除成本）", value: formatOptionalR(summary.average_net_r) },
  ];
  return (
    <>
      <div className="px-card pb-4">
        <FactList facts={facts} />
      </div>
      <ol aria-label="檢索結果" className="flex flex-col">
        {episodes.map((hit) => (
          <Hit hit={hit} key={hit.memory_id} />
        ))}
      </ol>
    </>
  );
}

/** 試著檢索：與 Agent 使用同一個索引。 */
export function MemorySearch() {
  const [searched, setSearched] = useState<string | null>(null);
  const query = useMemorySearch(searched);
  const view = toResourceView(query, "discard");

  return (
    <Card title="試著檢索">
      <SearchForm
        hint="與 Agent 使用同一個索引。例如型態的名稱 displacement、silver bullet。"
        isSearching={query.isFetching}
        label="想查的案例"
        onSearch={setSearched}
      />
      {searched !== null && view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="檢索失敗"
        />
      )}
      {searched !== null && view.kind === "ready" && <Results result={view.data} />}
    </Card>
  );
}
