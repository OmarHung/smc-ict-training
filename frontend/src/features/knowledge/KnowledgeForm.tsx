"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ChoiceField, type ChoiceOption } from "@/components/ChoiceField";
import { DateTimeField } from "@/components/DateTimeField";
import { SubmitError } from "@/components/SubmitError";
import { TextField } from "@/components/TextField";
import { knowledgeHref } from "@/features/agents/routes";
import { useCreateKnowledgeSource } from "@/hooks/useKnowledge";
import { toggleItem } from "@/lib/collections";
import { toApiError } from "@/services/apiError";
import type { PermittedUse, TemporalPolicy } from "@/types/knowledge";

import {
  buildKnowledgeRequest,
  INITIAL_KNOWLEDGE_VALUES,
  validateKnowledgeForm,
  type KnowledgeFormValues,
} from "./knowledgeFormValues";

const CONTENT_ROWS = 10;
const USE_OPTIONS: readonly ChoiceOption<PermittedUse>[] = [
  { value: "retrieval", label: "檢索" },
  { value: "training", label: "訓練" },
];
const TEMPORAL_OPTIONS: readonly ChoiceOption<TemporalPolicy>[] = [
  { value: "static_definition", label: "固定的定義" },
  { value: "dated", label: "有時間性" },
];

/** 匯入一份 Markdown。匯入不會立刻生效：核准之後 Agent 才檢索得到。 */
export function KnowledgeForm({ className }: { className?: string }) {
  const router = useRouter();
  const mutation = useCreateKnowledgeSource();
  const [values, setValues] = useState<KnowledgeFormValues>(INITIAL_KNOWLEDGE_VALUES);
  const [hasTried, setHasTried] = useState(false);
  const errors = hasTried ? validateKnowledgeForm(values) : {};
  const update = (patch: Partial<KnowledgeFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const text = (field: "slug" | "version" | "title" | "author" | "license" | "content") => ({
    error: errors[field],
    onChange: (value: string) => update({ [field]: value }),
    value: values[field],
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setHasTried(true);
    const request = buildKnowledgeRequest(values, new Date());
    if (request !== null) {
      mutation.mutate(request, { onSuccess: ({ id }) => router.push(knowledgeHref(id)) });
    }
  };

  return (
    <Card className={className} title="匯入來源">
      <form className="flex flex-col gap-5 px-card pb-card" noValidate onSubmit={submit}>
        <TextField {...text("title")} label="標題" />
        <TextField {...text("slug")} hint="同一份內容的各個版本用同一個代號。" label="代號 slug" />
        <TextField {...text("version")} label="版本" />
        <TextField {...text("author")} label="作者" />
        <TextField {...text("license")} hint="例如 internal、CC-BY-4.0。" label="授權" />
        <ChoiceField
          error={errors.permittedUses}
          legend="允許的用途"
          name="permitted-uses"
          onChange={(use) => update({ permittedUses: toggleItem(values.permittedUses, use) })}
          options={USE_OPTIONS}
          selected={values.permittedUses}
          type="checkbox"
        />
        <ChoiceField
          hint="有時間性的內容，分析更早的時刻時檢索不到，避免偷看未來。"
          legend="時間性"
          name="temporal-policy"
          onChange={(temporalPolicy) => update({ temporalPolicy })}
          options={TEMPORAL_OPTIONS}
          selected={[values.temporalPolicy]}
          type="radio"
        />
        <DateTimeField
          error={errors.availableAt}
          label="從什麼時候開始可以知道（UTC，留白是現在）"
          onChange={(availableAt) => update({ availableAt })}
          value={values.availableAt}
        />
        <TextField
          {...text("content")}
          hint="HTML、連結與像是指令的句子會被移除，匯入後可以看到移除了什麼。"
          label="內容（Markdown）"
          rows={CONTENT_ROWS}
        />
        <div className="flex flex-col items-start gap-3">
          <Button disabled={mutation.isPending} type="submit">
            {mutation.isPending ? "送出中…" : "匯入（等待審核）"}
          </Button>
          {mutation.error !== null && (
            <SubmitError error={toApiError(mutation.error)} title="匯入的請求失敗" />
          )}
        </div>
      </form>
    </Card>
  );
}
