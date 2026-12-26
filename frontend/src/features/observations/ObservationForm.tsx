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
import { observationHref } from "@/features/agents/routes";
import { describeEstimate, estimateCost } from "@/features/agents/usage";
import { useCreateObservation } from "@/hooks/useAgents";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { AgentOptions, Observation, ReviewSet } from "@/types/agents";
import type { PaperSession } from "@/types/paperTrading";

import {
  INITIAL_OBSERVATION_VALUES,
  readObservationForm,
  type ObservationFormValues,
} from "./observationFormValues";

/** 只有進行中的模擬交易可以旁觀。 */
function describeAccountHint(view: ResourceView<readonly PaperSession[]>, count: number): string {
  if (view.kind === "loading") {
    return "正在讀取模擬交易…";
  }
  if (view.kind === "error") {
    return "無法取得模擬交易的清單。";
  }
  return count === 0
    ? "目前沒有進行中的模擬交易；要先在「模擬交易帳戶」開始一個。"
    : "只列出進行中的模擬交易。旁觀不會改變它。";
}

type FormBodyProps = {
  options: AgentOptions;
  sessionsView: ResourceView<readonly PaperSession[]>;
  /** 過去的紀錄，用來推估費用。 */
  costRecords: readonly (Observation | ReviewSet)[];
};

function FormBody({ options, sessionsView, costRecords }: FormBodyProps) {
  const router = useRouter();
  const mutation = useCreateObservation();
  const [values, setValues] = useState<ObservationFormValues>(INITIAL_OBSERVATION_VALUES);
  const [hasTried, setHasTried] = useState(false);
  const update = (patch: Partial<ObservationFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));

  const { request, errors } = readObservationForm(values, options);
  const shown = hasTried ? errors : {};
  const running = (sessionsView.kind === "ready" ? sessionsView.data : []).filter(
    (session) => session.status === "running",
  );
  const estimate = estimateCost(costRecords, {
    model: options.model,
    pipeline: values.pipeline,
    tokenLimit: request?.max_total_tokens ?? 0,
  });
  const submit = () => {
    if (request !== null) {
      mutation.mutate(request, { onSuccess: ({ id }) => router.push(observationHref(id)) });
    }
  };

  return (
    <>
      <SelectField
        emptyLabel="請選擇"
        error={shown.accountId}
        hint={describeAccountHint(sessionsView, running.length)}
        label="模擬交易"
        onChange={(accountId) => update({ accountId })}
        options={running.map(({ id, name }) => ({ value: id, label: name }))}
        value={values.accountId}
      />
      <TextField
        error={shown.name}
        hint="方便辨識的名稱，可以重複。"
        label="旁觀的名稱"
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
        hint={`判斷到這個數量就自動停止。最多 ${formatCount(options.max_setups)}。`}
        inputMode="numeric"
        label="最多判斷幾個 Setup"
        onChange={(maxSetups) => update({ maxSetups })}
        value={values.maxSetups}
      />
      <TokenLimitField
        error={shown.maxTokens}
        hint="整份旁觀加起來的上限，用完就自動停止。"
        max={options.max_total_tokens}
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
        label="開始旁觀"
        onConfirm={submit}
      >
        <p>
          從現在起，這個模擬交易每出現一個新的 Setup，就用 {describePipeline(values.pipeline)}{" "}
          判斷一次，直到你停止或用完上限。
        </p>
        <CostWarning estimate={describeEstimate(estimate)} options={options} />
      </ConfirmAction>
    </>
  );
}

type ObservationFormProps = Omit<FormBodyProps, "options"> & {
  optionsView: ResourceView<AgentOptions>;
  className?: string;
};

/** 開始旁觀的表單。送出前一定要再確認一次：開始之後會持續產生費用。 */
export function ObservationForm({ optionsView, className, ...rest }: ObservationFormProps) {
  return (
    <LlmFormCard className={className} title="開始旁觀" view={optionsView}>
      {(options) => <FormBody options={options} {...rest} />}
    </LlmFormCard>
  );
}
