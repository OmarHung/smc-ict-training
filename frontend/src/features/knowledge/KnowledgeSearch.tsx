"use client";

import { useState } from "react";
import Link from "next/link";

import { ErrorState } from "@/components/ErrorState";
import { Card } from "@/components/Card";
import { LINK_CLASSES } from "@/components/linkClasses";
import { SearchForm } from "@/components/SearchForm";
import { knowledgeHref } from "@/features/agents/routes";
import { formatScore } from "@/features/backtesting/backtestFormat";
import { useKnowledgeSearch } from "@/hooks/useKnowledge";
import { toResourceView } from "@/lib/resourceView";
import type { KnowledgeHit } from "@/types/knowledge";

function Hits({ hits }: { hits: readonly KnowledgeHit[] }) {
  if (hits.length === 0) {
    return (
      <p className="px-card pb-card text-muted" role="status">
        沒有找到相關的內容。只檢索已經核准的來源。
      </p>
    );
  }
  return (
    <ol aria-label="檢索結果" className="flex flex-col">
      {hits.map((hit) => (
        <li className="flex flex-col gap-2 border-t border-rule px-card py-4" key={hit.chunk_id}>
          <p className="text-ink">{hit.heading}</p>
          <p className="break-words whitespace-pre-wrap text-secondary">{hit.content}</p>
          <p className="text-small text-muted">
            <Link className={LINK_CLASSES} href={knowledgeHref(hit.source_id)}>
              {hit.source_title}
            </Link>
            <span className="figure">
              {" "}
              {hit.source_version} · 分數 {formatScore(hit.score)}
            </span>
          </p>
        </li>
      ))}
    </ol>
  );
}

/** 試著檢索：與 Agent 使用同一個索引，可以先看它們會讀到什麼。 */
export function KnowledgeSearch() {
  const [searched, setSearched] = useState<string | null>(null);
  const query = useKnowledgeSearch(searched);
  const view = toResourceView(query, "discard");

  return (
    <Card title="試著檢索">
      <SearchForm
        hint="與 Agent 使用同一個索引，看看它們會讀到什麼。"
        isSearching={query.isFetching}
        label="想查的內容"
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
      {searched !== null && view.kind === "ready" && <Hits hits={view.data} />}
    </Card>
  );
}
