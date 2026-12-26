import { ChoiceField } from "@/components/ChoiceField";
import { TextField } from "@/components/TextField";
import { toggleItem } from "@/lib/collections";
import type { EvidenceSource, Pipeline } from "@/types/agents";

import { describePipeline, describeSource } from "./agentLabels";
import { describeTokenLimit } from "./usage";

const PIPELINES: readonly Pipeline[] = ["single_agent", "multi_agent"];
const SOURCES: readonly EvidenceSource[] = ["knowledge", "memory"];

type PipelineFieldProps = {
  value: Pipeline;
  onChange: (value: Pipeline) => void;
};

export function PipelineField({ value, onChange }: PipelineFieldProps) {
  return (
    <ChoiceField
      hint="多 Agent 由 8 個角色依序分工，費用大約是單一 Agent 的數倍。"
      legend="Agent 分工 pipeline"
      name="pipeline"
      onChange={onChange}
      options={PIPELINES.map((code) => ({ value: code, label: describePipeline(code) }))}
      selected={[value]}
      type="radio"
    />
  );
}

type DisabledSourcesFieldProps = {
  value: readonly EvidenceSource[];
  onChange: (value: EvidenceSource[]) => void;
};

export function DisabledSourcesField({ value, onChange }: DisabledSourcesFieldProps) {
  return (
    <ChoiceField
      hint="平常不用選。關掉其中一個，才能與開著的紀錄比較它有沒有幫助。"
      legend="關掉的資料來源（選填）"
      name="disabled_sources"
      onChange={(source) => onChange(toggleItem(value, source))}
      options={SOURCES.map((code) => ({ value: code, label: describeSource(code) }))}
      selected={value}
      type="checkbox"
    />
  );
}

type TokenLimitFieldProps = {
  value: string;
  max: number | null;
  hint: string;
  error?: string;
  onChange: (value: string) => void;
};

/** token 上限：費用的安全閥，所以每一張表單都要填。 */
export function TokenLimitField({ value, max, hint, error, onChange }: TokenLimitFieldProps) {
  const limit = max === null ? "" : `最多 ${describeTokenLimit(max)}。`;
  return (
    <TextField
      error={error}
      hint={`${hint}${limit}`}
      inputMode="numeric"
      label="token 上限 max_total_tokens"
      onChange={onChange}
      value={value}
    />
  );
}
