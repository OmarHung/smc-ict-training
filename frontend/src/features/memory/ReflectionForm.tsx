"use client";

import { useState } from "react";

import { ConfirmAction } from "@/components/ConfirmAction";
import { TokenLimitField } from "@/features/agents/AgentFields";
import { LlmFormCard } from "@/features/agents/LlmFormCard";
import { CostWarning } from "@/features/agents/LlmNotice";
import { useAgentOptions } from "@/hooks/useAgents";
import { useCreateReflection } from "@/hooks/useMemory";
import { parseCountInput } from "@/lib/formInput";
import { toResourceView } from "@/lib/resourceView";
import type { AgentOptions } from "@/types/agents";

const DEFAULT_MAX_TOKENS = "100000";

type FormBodyProps = {
  options: AgentOptions;
  episodeId: string;
};

function FormBody({ options, episodeId }: FormBodyProps) {
  const mutation = useCreateReflection();
  const [text, setText] = useState(DEFAULT_MAX_TOKENS);
  const [hasTried, setHasTried] = useState(false);
  // 上限由後端的設定決定，超過時後端會說明
  const { value: maxTotalTokens } = parseCountInput(text, 1, Number.MAX_SAFE_INTEGER);

  return (
    <>
      <p className="text-secondary">
        請 LLM 檢討這個案例：當時的理由對不對、學到什麼。寫好之後要人工核准，Agent 才讀得到。
      </p>
      <TokenLimitField
        error={hasTried && maxTotalTokens === null ? "請填大於 0 的整數。" : undefined}
        hint="用完就停下來。"
        max={null}
        onChange={setText}
        value={text}
      />
      <ConfirmAction
        canOpen={() => {
          setHasTried(true);
          return maxTotalTokens !== null;
        }}
        confirmLabel="確定開始"
        error={mutation.error}
        isPending={mutation.isPending}
        label="請 LLM 反思"
        onConfirm={() => {
          if (maxTotalTokens !== null) {
            mutation.mutate({ episodeId, maxTotalTokens });
          }
        }}
      >
        <CostWarning options={options} />
      </ConfirmAction>
    </>
  );
}

/** 請 LLM 檢討一個案例。 */
export function ReflectionForm({ episodeId }: { episodeId: string }) {
  const query = useAgentOptions();
  return (
    <LlmFormCard title="新的反思" view={toResourceView(query, "discard")}>
      {(options) => <FormBody episodeId={episodeId} options={options} />}
    </LlmFormCard>
  );
}
