"use client";

import { useRouter } from "next/navigation";

import { Card } from "@/components/Card";
import { ConfirmAction } from "@/components/ConfirmAction";
import { DetailSection } from "@/components/DetailList";
import { DetailPage } from "@/components/DetailPage";
import { FactList } from "@/components/FactList";
import { JsonDetails } from "@/components/JsonDetails";
import { StatusBadge } from "@/components/StatusBadge";
import { FailureNote } from "@/features/agents/cells";
import { CostWarning } from "@/features/agents/LlmNotice";
import { OutcomeCounts } from "@/features/agents/OutcomeCounts";
import { listConditionFacts, listTimeFacts } from "@/features/agents/recordFacts";
import { REVIEWS_HREF } from "@/features/agents/routes";
import { RunsPanel } from "@/features/agents/RunsPanel";
import { listUsageFacts } from "@/features/agents/usage";
import { backtestHref } from "@/features/backtesting/backtests";
import {
  useAgentOptions,
  useReplayBacktest,
  useRetryReview,
  useReviewSet,
} from "@/hooks/useAgents";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { AGENT_STATUS_PRESENTATION } from "@/lib/status";
import type { ReviewSetDetail } from "@/types/agents";

type ReviewProps = {
  review: ReviewSetDetail;
};

/** 完成的審查可以拿來回測（不花錢）；失敗的可以接著做（只問還沒問過的，會花錢）。 */
function ReviewActions({ review }: ReviewProps) {
  const router = useRouter();
  const retry = useRetryReview();
  const replay = useReplayBacktest();
  const options = useAgentOptions().data;

  if (review.status === "succeeded") {
    return (
      <ConfirmAction
        confirmLabel="開始回測"
        error={replay.error}
        isPending={replay.isPending}
        label="用這份審查回測"
        onConfirm={() =>
          replay.mutate(review, { onSuccess: (id) => router.push(backtestHref(id)) })
        }
      >
        <p>
          會建立一個新的回測，把「照規則做」與「只做 LLM
          核准的」並排比較。只使用已經存下來的結論，不會再呼叫 LLM，也不會產生費用。
        </p>
      </ConfirmAction>
    );
  }
  if (review.status !== "failed" || options === undefined) {
    return null;
  }
  return (
    <ConfirmAction
      confirmLabel="確定繼續"
      error={retry.error}
      isPending={retry.isPending}
      label="接著做完"
      onConfirm={() => retry.mutate(review.id)}
    >
      <p>已經審查過的 {formatCount(review.reviewed_count)} 個 Setup 會保留，只問剩下的。</p>
      <CostWarning options={options} />
    </ConfirmAction>
  );
}

function StatusCard({ review }: ReviewProps) {
  const total = review.setup_count === null ? EMPTY_VALUE : formatCount(review.setup_count);
  const facts = [
    { label: "審查過的 Setup / 全部", value: `${formatCount(review.reviewed_count)} / ${total}` },
    ...listTimeFacts(review),
  ];

  return (
    <Card aside={<StatusBadge {...AGENT_STATUS_PRESENTATION[review.status]} />} title="審查的狀態">
      <div className="flex flex-col gap-5 px-card pb-card">
        {review.error_message !== null && <FailureNote message={review.error_message} />}
        <OutcomeCounts counts={review.outcome_counts} />
        <FactList facts={facts} />
        <DetailSection title="用量">
          <FactList facts={listUsageFacts(review, review.max_total_tokens)} />
        </DetailSection>
        <DetailSection title="判斷的條件">
          <FactList facts={listConditionFacts(review)} />
        </DetailSection>
        <JsonDetails title="完整的回測設定" value={review.spec} />
        <ReviewActions review={review} />
      </div>
    </Card>
  );
}

/** 一份審查的進度、用量、條件，以及每個 Setup 的結論。 */
export function ReviewPage({ reviewId }: { reviewId: string }) {
  const query = useReviewSet(reviewId);

  return (
    <DetailPage
      backHref={REVIEWS_HREF}
      backLabel="返回審查清單"
      noun="審查"
      onRefresh={() => void query.refetch()}
      summary={(review) => `${AGENT_STATUS_PRESENTATION[review.status].label}。`}
      title={(review) => `審查 ${review.name}`}
      view={toResourceView(query, "keep")}
    >
      {(review) => (
        <>
          <StatusCard review={review} />
          <RunsPanel
            emptyMessage="還沒有任何 Setup 的結論。"
            reviewSetId={review.id}
            status={review.status}
          />
        </>
      )}
    </DetailPage>
  );
}
