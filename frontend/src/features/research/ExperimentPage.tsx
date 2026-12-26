"use client";

import { Card } from "@/components/Card";
import { ConfirmAction } from "@/components/ConfirmAction";
import { DetailPage } from "@/components/DetailPage";
import { FactList } from "@/components/FactList";
import { StatusBadge } from "@/components/StatusBadge";
import { FailureNote } from "@/features/agents/cells";
import { listTimeFacts, shortDigest } from "@/features/agents/recordFacts";
import { useExperiment, useResearchCatalog, useRetryExperiment } from "@/hooks/useResearch";
import { toResourceView } from "@/lib/resourceView";
import type { Experiment, ResearchCatalog } from "@/types/research";

import {
  describePattern,
  describeVariant,
  presentExperiment,
  RESEARCH_HREF,
} from "./researchLabels";
import { VariantResultItem } from "./VariantResults";

type RegistrationProps = {
  experiment: Experiment;
  catalog: ResearchCatalog | undefined;
};

function RegistrationCard({ experiment, catalog }: RegistrationProps) {
  const retry = useRetryExperiment();
  return (
    <Card aside={<StatusBadge {...presentExperiment(experiment)} />} title="登記的內容">
      <div className="flex flex-col gap-5 px-card pb-card">
        {experiment.error_message !== null && <FailureNote message={experiment.error_message} />}
        <p className="break-words whitespace-pre-wrap text-ink">{experiment.hypothesis}</p>
        <FactList
          facts={[
            { label: "型態", value: describePattern(experiment.pattern, catalog) },
            { label: "時間框架", value: experiment.timeframe },
            { label: "登記編號", value: shortDigest(experiment.digest) },
            ...listTimeFacts(experiment),
          ]}
        />
        {experiment.status === "failed" && (
          <ConfirmAction
            confirmLabel="確定重試"
            error={retry.error}
            isPending={retry.isPending}
            label="重跑實驗"
            onConfirm={() => retry.mutate(experiment.id)}
          >
            <p>登記的內容不變，不會多算嘗試次數。</p>
          </ConfirmAction>
        )}
      </div>
    </Card>
  );
}

/** 一個實驗的登記內容，以及每一組條件的成績。 */
export function ExperimentPage({ experimentId }: { experimentId: string }) {
  const query = useExperiment(experimentId);
  const catalog = useResearchCatalog().data;

  return (
    <DetailPage
      backHref={RESEARCH_HREF}
      backLabel="返回策略研究"
      noun="實驗"
      onRefresh={() => void query.refetch()}
      summary={() => "用的是已經看過的行情：通過只代表值得送去驗收，不代表會賺錢。"}
      title={(item) => `實驗 ${item.name}`}
      view={toResourceView(query, "keep")}
    >
      {(experiment) => (
        <>
          <RegistrationCard catalog={catalog} experiment={experiment} />
          <Card title="每一組條件的結果">
            <p className="px-card pb-4 text-secondary">
              命中的意思是：型態出現之後，價格先往預測方向走 1 個 ATR，而不是先往反方向走。
            </p>
            <ul>
              {experiment.variants.map((conditions, index) => (
                <VariantResultItem
                  key={index}
                  result={experiment.results?.[index] ?? null}
                  title={describeVariant(conditions, catalog)}
                />
              ))}
            </ul>
          </Card>
        </>
      )}
    </DetailPage>
  );
}
