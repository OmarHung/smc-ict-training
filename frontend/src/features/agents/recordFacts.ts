import type { Fact } from "@/components/FactList";
import { EMPTY_VALUE, formatCount, formatUtcDateTime, formatUtcMinute } from "@/lib/format";
import type { LlmIdentity } from "@/types/agents";

import { describeDisabledSources, describePipeline } from "./agentLabels";
import { describeModel } from "./usage";

const DIGEST_LENGTH = 12;

/** 雜湊只顯示前幾碼，足以分辨是不是同一個版本。 */
export function shortDigest(digest: string | null): string {
  return digest === null ? EMPTY_VALUE : digest.slice(0, DIGEST_LENGTH);
}

function momentOrEmpty(value: string | null): string {
  return value === null ? EMPTY_VALUE : formatUtcDateTime(value);
}

interface JobTimes {
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  requested_by: string;
}

export function listTimeFacts(record: JobTimes): Fact[] {
  return [
    { label: "建立時間", value: formatUtcDateTime(record.created_at) },
    { label: "開始時間", value: momentOrEmpty(record.started_at) },
    { label: "完成時間", value: momentOrEmpty(record.finished_at) },
    { label: "建立者", value: record.requested_by },
  ];
}

type Conditions = LlmIdentity & {
  pipeline: string;
  disabled_sources: readonly string[];
  knowledge_cutoff: string | null;
  max_setups: number;
  prompt_digest: string | null;
  knowledge_digest: string | null;
  tool_version: string | null;
  spec_fingerprint: string;
};

/** 用什麼條件判斷的：條件相同的紀錄才能直接比較。 */
export function listConditionFacts(record: Conditions): Fact[] {
  return [
    { label: "LLM", value: describeModel(record) },
    { label: "Agent 分工", value: describePipeline(record.pipeline) },
    { label: "資料來源", value: describeDisabledSources(record.disabled_sources) },
    {
      label: "知識截止日",
      value:
        record.knowledge_cutoff === null ? "沒有設定" : formatUtcMinute(record.knowledge_cutoff),
    },
    { label: "Setup 上限", value: formatCount(record.max_setups) },
    { label: "設定指紋", value: record.spec_fingerprint },
    { label: "prompt 版本", value: shortDigest(record.prompt_digest) },
    { label: "知識庫內容", value: shortDigest(record.knowledge_digest) },
    { label: "工具版本", value: record.tool_version ?? EMPTY_VALUE },
  ];
}

/** 每種結論有幾個 Setup。 */
export function countOutcomes(counts: Readonly<Record<string, number>> | null): [string, number][] {
  return counts === null ? [] : Object.entries(counts);
}
