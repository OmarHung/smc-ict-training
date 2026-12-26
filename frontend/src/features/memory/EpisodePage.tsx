"use client";

import Link from "next/link";

import { Card } from "@/components/Card";
import { DetailSection } from "@/components/DetailList";
import { DetailPage } from "@/components/DetailPage";
import { FactList } from "@/components/FactList";
import { JsonDetails } from "@/components/JsonDetails";
import { LINK_CLASSES } from "@/components/linkClasses";
import { agentRunHref, MEMORY_HREF } from "@/features/agents/routes";
import { SetupEvidence } from "@/features/backtesting/TradeDetail";
import { CheckList } from "@/features/paperTrading/SignalEvidence";
import { useEpisode } from "@/hooks/useMemory";
import { formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import type { MemoryEpisodeDetail } from "@/types/memory";

import { listDecisionFacts, listEpisodeCaveats, listResultFacts } from "./episodeFacts";
import { ReflectionCard } from "./ReflectionCard";
import { ReflectionForm } from "./ReflectionForm";

type EpisodeProps = {
  episode: MemoryEpisodeDetail;
};

/** 決策當時已經知道的事，與後來的結果分成兩張卡片，不混在一起。 */
function DecisionCard({ episode }: EpisodeProps) {
  const { setup, checks, risk_checks: riskChecks } = episode.original;
  const allChecks = [...(checks ?? []), ...(riskChecks ?? [])];

  return (
    <Card title="當時的決定">
      <div className="flex flex-col gap-5 px-card pb-card">
        <FactList facts={listDecisionFacts(episode)} />
        {episode.agent_run_id !== null && (
          <Link className={LINK_CLASSES} href={agentRunHref(episode.agent_run_id)}>
            查看 LLM 當時的完整報告
          </Link>
        )}
        {allChecks.length > 0 && (
          <DetailSection heading="h4" title="每一項檢查 Checks">
            <CheckList checks={allChecks} emptyNote="沒有記錄檢查。" label="決策的檢查" />
          </DetailSection>
        )}
        <SetupEvidence setup={setup ?? null} />
      </div>
    </Card>
  );
}

function ResultCard({ episode }: EpisodeProps) {
  return (
    <Card title="後來的結果">
      <div className="flex flex-col gap-5 px-card pb-card">
        {listEpisodeCaveats(episode).map((caveat) => (
          <p className="text-warning" key={caveat}>
            {caveat}
          </p>
        ))}
        <FactList facts={listResultFacts(episode)} />
        <JsonDetails
          title="完整的紀錄與版本"
          value={{
            original: episode.original,
            result: episode.result,
            versions: episode.versions,
          }}
        />
      </div>
    </Card>
  );
}

/** 一個案例：當時的決定、後來的結果，以及 LLM 的反思。 */
export function EpisodePage({ episodeId }: { episodeId: string }) {
  const query = useEpisode(episodeId);

  return (
    <DetailPage
      backHref={MEMORY_HREF}
      backLabel="返回交易記憶"
      noun="案例"
      onRefresh={() => void query.refetch()}
      summary={(episode) => `${formatUtcMinute(episode.decision_at)} 的決定。`}
      title={(episode) => `${episode.symbol} ${episode.definition}`}
      view={toResourceView(query, "keep")}
    >
      {(episode) => (
        <>
          <ResultCard episode={episode} />
          <DecisionCard episode={episode} />
          {episode.reflections.map((reflection) => (
            <ReflectionCard key={reflection.id} summary={reflection} />
          ))}
          <ReflectionForm episodeId={episode.id} />
        </>
      )}
    </DetailPage>
  );
}
