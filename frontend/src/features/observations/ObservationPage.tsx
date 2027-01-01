"use client";

import Link from "next/link";

import { Card } from "@/components/Card";
import { ConfirmAction } from "@/components/ConfirmAction";
import { DetailSection } from "@/components/DetailList";
import { DetailPage } from "@/components/DetailPage";
import { FactList } from "@/components/FactList";
import { LINK_CLASSES } from "@/components/linkClasses";
import { StatusBadge } from "@/components/StatusBadge";
import { FailureNote } from "@/features/agents/cells";
import { CostWarning } from "@/features/agents/LlmNotice";
import { NoteList } from "@/features/agents/NoteList";
import { OutcomeCounts } from "@/features/agents/OutcomeCounts";
import { listConditionFacts, listTimeFacts } from "@/features/agents/recordFacts";
import { OBSERVATIONS_HREF } from "@/features/agents/routes";
import { RunsPanel } from "@/features/agents/RunsPanel";
import { TradingComparisonTable } from "@/features/agents/TradingComparisonTable";
import { describeModel, listUsageFacts } from "@/features/agents/usage";
import { paperAccountHref } from "@/features/paperTrading/routes";
import {
  useAgentOptions,
  useObservation,
  useResumeObservation,
  useStopObservation,
} from "@/hooks/useAgents";
import { PAPER_IDLE_REFRESH_INTERVAL_MS, usePaperSession } from "@/hooks/usePaperTrading";
import { formatCount, formatUtcMinute } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION } from "@/lib/status";
import type { ObservationDetail } from "@/types/agents";

type ObservationProps = {
  observation: ObservationDetail;
};

/** 進行中的可以停止，失敗的可以恢復；已經停止的不能再做任何事。 */
function ObservationActions({ observation }: ObservationProps) {
  const stop = useStopObservation();
  const resume = useResumeObservation();
  const options = useAgentOptions().data;

  if (observation.status === "stopped") {
    return null;
  }
  return (
    <div className="flex flex-col gap-4">
      {observation.status === "failed" && options !== undefined && (
        <ConfirmAction
          confirmLabel="確定恢復"
          error={resume.error}
          isPending={resume.isPending}
          label="恢復旁觀"
          onConfirm={() => resume.mutate(observation.id)}
        >
          <p>會從現在繼續判斷新的 Setup；停下來的期間已經到期的記成「錯過」，不會補問。</p>
          <CostWarning options={options} />
        </ConfirmAction>
      )}
      <ConfirmAction
        confirmLabel="確定停止"
        error={stop.error}
        isPending={stop.isPending}
        label="停止旁觀"
        onConfirm={() => stop.mutate(observation.id)}
      >
        <p>停止之後不能恢復，已經存下來的判斷會保留。正在進行的那一次判斷會做完。</p>
        <p>模擬交易不受影響，會照常進行。</p>
      </ConfirmAction>
    </div>
  );
}

function StatusCard({ observation }: ObservationProps) {
  const session = usePaperSession(observation.account_id, PAPER_IDLE_REFRESH_INTERVAL_MS).data;
  const judged = Math.max(0, (observation.setup_count ?? 0) - observation.missed_count);
  const waiting = observation.status === "observing" && observation.error_message === null;
  const facts = [
    { label: "模擬帳戶", value: session?.name ?? observation.account_id },
    { label: "模型", value: describeModel(observation) },
    {
      label: "已判斷 / 上限（筆）",
      value: `${formatCount(judged)} / ${formatCount(observation.max_setups)}`,
    },
    { label: "錯過的訊號", value: formatCount(observation.missed_count) },
    ...(session?.as_of ? [{ label: "模擬行情進度", value: formatUtcMinute(session.as_of) }] : []),
  ];

  return (
    <Card
      aside={<StatusBadge {...AGENT_STATUS_PRESENTATION[observation.status]} />}
      title="旁觀進度"
    >
      <div className="flex flex-col gap-5 px-card pb-card">
        {observation.error_message !== null && <FailureNote message={observation.error_message} />}
        {waiting && judged === 0 && (
          <p className="text-secondary">
            正在等待第一個符合策略的訊號。旁觀會自動檢查新訊號，判斷後會出現在下方的「逐筆判斷」。
          </p>
        )}
        <OutcomeCounts counts={observation.outcome_counts} />
        <FactList facts={facts} />
        <Link className={`self-start ${LINK_CLASSES}`} href={paperAccountHref(observation.account_id)}>
          查看模擬交易帳戶
        </Link>
      </div>
    </Card>
  );
}

/** 聽 LLM 的，和全部照做，差多少。 */
function ScoreCard({ observation }: ObservationProps) {
  return (
    <Card title="模擬績效比較">
      {observation.trading === null ? (
        <p className="px-card pb-4 text-muted">
          要等已判斷的訊號有模擬成交並出場，才會在這裡開始比較績效。
        </p>
      ) : (
        <TradingComparisonTable
          comparison={observation.trading}
          label="聽 LLM 與全部照做的比較"
          names={["LLM"]}
        />
      )}
      <div className="px-card pt-2 pb-card">
        <NoteList label="比較的說明" notes={observation.notes} />
      </div>
    </Card>
  );
}

/** 一份旁觀的進度、成績，以及每一個判斷。 */
export function ObservationPage({ observationId }: { observationId: string }) {
  const query = useObservation(observationId);

  return (
    <DetailPage
      backHref={OBSERVATIONS_HREF}
      backLabel="返回旁觀清單"
      noun="旁觀"
      onRefresh={() => void query.refetch()}
      summary={() => "AI 會記錄它對新訊號的判斷，模擬帳戶仍依原策略進出場。"}
      title={(item) => `旁觀 ${item.name}`}
      view={toResourceView(query, "keep")}
    >
      {(observation) => (
        <>
          <StatusCard observation={observation} />
          <RunsPanel
            emptyMessage="目前沒有逐筆判斷。"
            reviewSetId={observation.id}
            status={observation.status}
            title="逐筆判斷"
          />
          <ScoreCard observation={observation} />
          <Card title="管理旁觀">
            <div className="flex flex-col gap-4 px-card pb-card">
              <details>
                <summary className={`w-fit cursor-pointer ${LINK_CLASSES}`}>設定與用量</summary>
                <div className="mt-4 flex flex-col gap-4">
                  <FactList facts={listTimeFacts(observation)} />
                  <DetailSection title="用量">
                    <FactList facts={listUsageFacts(observation, observation.max_total_tokens)} />
                  </DetailSection>
                  <DetailSection title="判斷的條件">
                    <FactList facts={listConditionFacts(observation)} />
                  </DetailSection>
                </div>
              </details>
              <ObservationActions observation={observation} />
            </div>
          </Card>
        </>
      )}
    </DetailPage>
  );
}
