"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { ConfirmAction } from "@/components/ConfirmAction";
import { SelectField } from "@/components/SelectField";
import { TextField } from "@/components/TextField";
import {
  DisabledSourcesField,
  PipelineField,
  TokenLimitField,
} from "@/features/agents/AgentFields";
import { describePipeline } from "@/features/agents/agentLabels";
import { LlmFormCard } from "@/features/agents/LlmFormCard";
import { CostWarning } from "@/features/agents/LlmNotice";
import { reviewHref } from "@/features/agents/routes";
import { describeEstimate, estimateCost } from "@/features/agents/usage";
import { useCreateReview } from "@/hooks/useAgents";
import { formatCount, formatUtcMinute } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { AgentOptions, ReviewSet } from "@/types/agents";
import type { BacktestJob } from "@/types/backtest";

import { INITIAL_REVIEW_VALUES, readReviewForm, type ReviewFormValues } from "./reviewFormValues";

function describeBacktest(job: BacktestJob): string {
  const dayOf = (moment: string) => formatUtcMinute(moment).slice(0, "2026-01-01".length);
  return `${job.name}（${dayOf(job.range_start)} → ${dayOf(job.range_end)}）`;
}

type FormBodyProps = {
  options: AgentOptions;
  backtestsView: ResourceView<readonly BacktestJob[]>;
  /** 過去的審查，用來推估費用。 */
  reviews: readonly ReviewSet[];
};

function FormBody({ options, backtestsView, reviews }: FormBodyProps) {
  const router = useRouter();
  const mutation = useCreateReview();
  const [values, setValues] = useState<ReviewFormValues>(INITIAL_REVIEW_VALUES);
  const [hasTried, setHasTried] = useState(false);
  const update = (patch: Partial<ReviewFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));

  const { request, errors } = readReviewForm(values, options);
  const shown = hasTried ? errors : {};
  const finished = (backtestsView.kind === "ready" ? backtestsView.data : []).filter(
    (job) => job.status === "succeeded",
  );
  const estimate = estimateCost(reviews, {
    model: options.model,
    pipeline: values.pipeline,
    tokenLimit: request?.max_total_tokens ?? 0,
  });
  const submit = () => {
    if (request !== null) {
      mutation.mutate(request, { onSuccess: ({ id }) => router.push(reviewHref(id)) });
    }
  };

  return (
    <>
      <SelectField
        emptyLabel="請選擇"
        error={shown.backtestId}
        hint={
          backtestsView.kind === "error"
            ? "無法取得回測的清單。"
            : "審查沿用這個回測的策略、標的與時間範圍，逐一判斷裡面的每個 Setup。"
        }
        label="以哪一個回測為準"
        onChange={(backtestId) => update({ backtestId })}
        options={finished.map((job) => ({ value: job.id, label: describeBacktest(job) }))}
        value={values.backtestId}
      />
      <TextField
        error={shown.name}
        hint="方便辨識的名稱，可以重複。"
        label="審查的名稱"
        onChange={(name) => update({ name })}
        value={values.name}
      />
      <PipelineField onChange={(pipeline) => update({ pipeline })} value={values.pipeline} />
      <DisabledSourcesField
        onChange={(disabledSources) => update({ disabledSources })}
        value={values.disabledSources}
      />
      <TextField
        error={shown.maxSetups}
        hint={`回測裡的 Setup 超過這個數量就完全不執行，不會花錢。最多 ${formatCount(options.max_setups)}。`}
        inputMode="numeric"
        label="Setup 數量上限 max_setups"
        onChange={(maxSetups) => update({ maxSetups })}
        value={values.maxSetups}
      />
      <TokenLimitField
        error={shown.maxTokens}
        hint="用完之後，剩下的 Setup 一律記成沒有結論。"
        max={options.max_total_tokens}
        onChange={(maxTokens) => update({ maxTokens })}
        value={values.maxTokens}
      />
      <ConfirmAction
        canOpen={() => {
          setHasTried(true);
          return request !== null;
        }}
        confirmLabel="確定建立"
        error={mutation.error}
        isPending={mutation.isPending}
        label="建立審查"
        onConfirm={submit}
      >
        <p>
          會用{describePipeline(values.pipeline)}審查這個回測裡的每個 Setup，最多{" "}
          <span className="figure text-ink">{values.maxSetups}</span> 個。
        </p>
        <CostWarning estimate={describeEstimate(estimate)} options={options} />
      </ConfirmAction>
    </>
  );
}

type ReviewFormProps = Omit<FormBodyProps, "options"> & {
  optionsView: ResourceView<AgentOptions>;
  className?: string;
};

/** 建立審查的表單。送出前一定要再確認一次費用。 */
export function ReviewForm({ optionsView, className, ...rest }: ReviewFormProps) {
  return (
    <LlmFormCard className={className} title="建立審查" view={optionsView}>
      {(options) => <FormBody options={options} {...rest} />}
    </LlmFormCard>
  );
}
