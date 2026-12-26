"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { ConfirmAction } from "@/components/ConfirmAction";
import { TextField } from "@/components/TextField";
import { PipelineField, TokenLimitField } from "@/features/agents/AgentFields";
import { describePipeline } from "@/features/agents/agentLabels";
import { LlmFormCard } from "@/features/agents/LlmFormCard";
import { CostWarning } from "@/features/agents/LlmNotice";
import { evaluationHref } from "@/features/agents/routes";
import { describeEstimate, estimateCost } from "@/features/agents/usage";
import { useCreateEvaluation } from "@/hooks/useAgents";
import type { ResourceView } from "@/lib/resourceView";
import type { AgentOptions, Evaluation } from "@/types/agents";

import {
  INITIAL_EVALUATION_VALUES,
  MAX_REPEATS,
  readEvaluationForm,
  type EvaluationFormValues,
} from "./evaluationFormValues";

type FormBodyProps = {
  options: AgentOptions;
  evaluations: readonly Evaluation[];
};

function FormBody({ options, evaluations }: FormBodyProps) {
  const router = useRouter();
  const mutation = useCreateEvaluation();
  const [values, setValues] = useState<EvaluationFormValues>(INITIAL_EVALUATION_VALUES);
  const [hasTried, setHasTried] = useState(false);
  const update = (patch: Partial<EvaluationFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));

  const { request, errors } = readEvaluationForm(values);
  const shown = hasTried ? errors : {};
  const estimate = estimateCost(evaluations, {
    model: options.model,
    pipeline: values.pipeline,
    tokenLimit: request?.max_total_tokens ?? 0,
  });
  const submit = () => {
    if (request !== null) {
      mutation.mutate(request, { onSuccess: ({ id }) => router.push(evaluationHref(id)) });
    }
  };

  return (
    <>
      <TextField
        error={shown.name}
        hint="方便辨識的名稱，可以重複。"
        label="評估的名稱"
        onChange={(name) => update({ name })}
        value={values.name}
      />
      <PipelineField onChange={(pipeline) => update({ pipeline })} value={values.pipeline} />
      <TextField
        error={shown.repeats}
        hint={`重複做可以看出回答穩不穩定，費用也會跟著倍增。最多 ${MAX_REPEATS} 次。`}
        inputMode="numeric"
        label="每一題做幾次"
        onChange={(repeats) => update({ repeats })}
        value={values.repeats}
      />
      <TokenLimitField
        error={shown.maxTokens}
        hint="用完時沒有做到的題目不計分。"
        max={null}
        onChange={(maxTokens) => update({ maxTokens })}
        value={values.maxTokens}
      />
      <ConfirmAction
        canOpen={() => {
          setHasTried(true);
          return request !== null;
        }}
        confirmLabel="確定開始"
        error={mutation.error}
        isPending={mutation.isPending}
        label="開始評估"
        onConfirm={submit}
      >
        <p>
          會用{describePipeline(values.pipeline)}做完整份題庫，每一題做{" "}
          <span className="figure text-ink">{values.repeats}</span> 次。
        </p>
        <CostWarning estimate={describeEstimate(estimate)} options={options} />
      </ConfirmAction>
    </>
  );
}

type EvaluationFormProps = Omit<FormBodyProps, "options"> & {
  optionsView: ResourceView<AgentOptions>;
  className?: string;
};

export function EvaluationForm({ optionsView, className, ...rest }: EvaluationFormProps) {
  return (
    <LlmFormCard className={className} title="開始評估" view={optionsView}>
      {(options) => <FormBody options={options} {...rest} />}
    </LlmFormCard>
  );
}
