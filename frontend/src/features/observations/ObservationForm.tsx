"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { ConfirmAction } from "@/components/ConfirmAction";
import { LINK_CLASSES } from "@/components/linkClasses";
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
import { PAPER_TRADING_HREF } from "@/features/paperTrading/routes";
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
    ? "目前沒有進行中的模擬交易。"
    : "選擇一個進行中的帳戶。已有旁觀時，從旁觀清單開啟即可。";
}

type FormBodyProps = {
  options: AgentOptions;
  sessionsView: ResourceView<readonly PaperSession[]>;
  initialAccountId?: string;
  observations: readonly Observation[];
  /** 過去的紀錄，用來推估費用。 */
  costRecords: readonly (Observation | ReviewSet)[];
};

function FormBody({
  options,
  sessionsView,
  initialAccountId,
  observations,
  costRecords,
}: FormBodyProps) {
  const router = useRouter();
  const mutation = useCreateObservation();
  const [values, setValues] = useState<ObservationFormValues>(() => ({
    ...INITIAL_OBSERVATION_VALUES,
    accountId: initialAccountId ?? "",
  }));
  const [hasTried, setHasTried] = useState(false);
  const update = (patch: Partial<ObservationFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));

  const running = (sessionsView.kind === "ready" ? sessionsView.data : []).filter(
    (session) => session.status === "running",
  );
  const accountId = running.some(({ id }) => id === values.accountId) ? values.accountId : "";
  const watching = observations.find(
    (record) => record.account_id === accountId && record.status === "observing",
  );
  const { request, errors } = readObservationForm({ ...values, accountId }, options);
  const shown = hasTried ? errors : {};
  const estimate = estimateCost(costRecords, {
    model: options.model,
    pipeline: values.pipeline,
    tokenLimit: request?.max_total_tokens ?? 0,
  });
  const submit = () => {
    if (request !== null && !watching) {
      mutation.mutate(request, { onSuccess: ({ id }) => router.push(observationHref(id)) });
    }
  };

  const picker = (
    <SelectField
      emptyLabel="請選擇"
      error={shown.accountId}
      hint={describeAccountHint(sessionsView, running.length)}
      label="模擬交易"
      onChange={(id) => update({ accountId: id })}
      options={running.map(({ id, name }) => ({ value: id, label: name }))}
      value={accountId}
    />
  );

  if (running.length === 0) {
    return (
      <>
        {picker}
        {sessionsView.kind === "ready" && (
          <Link className={`self-start ${LINK_CLASSES}`} href={PAPER_TRADING_HREF}>
            先建立模擬交易帳戶
          </Link>
        )}
      </>
    );
  }

  if (watching) {
    return (
      <>
        {picker}
        <p className="text-secondary">這個帳戶已有進行中的旁觀。</p>
        <Link className={`self-start ${LINK_CLASSES}`} href={observationHref(watching.id)}>
          查看現有旁觀
        </Link>
      </>
    );
  }

  return (
    <>
      {picker}
      <TextField
        error={shown.name}
        hint="方便辨識的名稱，可以重複。"
        label="旁觀的名稱"
        onChange={(name) => update({ name })}
        value={values.name}
      />
      <PipelineField onChange={(pipeline) => update({ pipeline })} value={values.pipeline} />
      <TextField
        error={shown.maxSetups}
        hint={`判斷到這個數量就自動停止。最多 ${formatCount(options.max_setups)}。`}
        inputMode="numeric"
        label="最多判斷幾筆訊號"
        onChange={(maxSetups) => update({ maxSetups })}
        value={values.maxSetups}
      />
      <details open={shown.maxTokens ? true : undefined}>
        <summary className={`w-fit cursor-pointer ${LINK_CLASSES}`}>進階設定</summary>
        <div className="mt-4 flex flex-col gap-4">
          <DisabledSourcesField
            onChange={(disabledSources) => update({ disabledSources })}
            value={values.disabledSources}
          />
          <TokenLimitField
            error={shown.maxTokens}
            hint="整份旁觀的用量上限。用完後自動停止。"
            max={options.max_total_tokens}
            onChange={(maxTokens) => update({ maxTokens })}
            value={values.maxTokens}
          />
        </div>
      </details>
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
          從現在起，這個模擬交易每出現一個符合策略的訊號，就用 {describePipeline(values.pipeline)}{" "}
          判斷一次，直到你停止或用完上限。
        </p>
        <CostWarning estimate={describeEstimate(estimate)} options={options} />
      </ConfirmAction>
    </>
  );
}

type ObservationFormProps = Omit<FormBodyProps, "options"> & {
  optionsView: ResourceView<AgentOptions>;
};

/** 開始旁觀的表單。送出前一定要再確認一次：開始之後會持續產生費用。 */
export function ObservationForm({ optionsView, ...rest }: ObservationFormProps) {
  return (
    <LlmFormCard title="開始旁觀" view={optionsView}>
      {(options) => <FormBody key={rest.initialAccountId} options={options} {...rest} />}
    </LlmFormCard>
  );
}
