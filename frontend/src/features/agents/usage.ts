import type { Fact } from "@/components/FactList";
import { EMPTY_VALUE, formatCount, formatFixed } from "@/lib/format";
import type { LlmIdentity, LlmUsage } from "@/types/agents";

const USD_FRACTION_DIGITS = 2;
const MS_PER_SECOND = 1_000;
const TOKENS_PER_MILLION = 1_000_000;

/** 估計費用；沒有設定價格時是破折號。 */
export function formatUsd(value: number | null): string {
  return value === null ? EMPTY_VALUE : `US$${formatFixed(value, USD_FRACTION_DIGITS)}`;
}

export function formatSeconds(milliseconds: number | null): string {
  return milliseconds === null ? EMPTY_VALUE : `${formatFixed(milliseconds / MS_PER_SECOND, 1)} 秒`;
}

/** 所有 token 的總和，與後端計算 token 上限的方式相同。 */
export function totalTokens(usage: LlmUsage): number {
  return (
    usage.input_tokens + usage.output_tokens + usage.cache_read_tokens + usage.cache_write_tokens
  );
}

/** 用了哪一個 LLM。離線 provider 直接說明不是 LLM。 */
export function describeModel(identity: LlmIdentity): string {
  if (identity.is_simulated) {
    return "離線 provider（不是 LLM）";
  }
  return identity.effort === null ? identity.model : `${identity.model} · ${identity.effort}`;
}

export function listUsageFacts(usage: LlmUsage, maxTotalTokens: number): Fact[] {
  return [
    { label: "估計費用", value: formatUsd(usage.estimated_cost_usd) },
    {
      label: "已用 token / 上限",
      value: `${formatCount(totalTokens(usage))} / ${formatCount(maxTotalTokens)}`,
    },
    { label: "輸入 token", value: formatCount(usage.input_tokens) },
    { label: "輸出 token", value: formatCount(usage.output_tokens) },
    { label: "快取讀取", value: formatCount(usage.cache_read_tokens) },
    { label: "快取寫入", value: formatCount(usage.cache_write_tokens) },
  ];
}

type CostRecord = LlmUsage &
  LlmIdentity & { pipeline: string; status: string; setup_count?: number | null };

/** 還沒做完的紀錄：Setup 數是預定的數量，費用只有做完的部分，相除會失真。 */
const UNFINISHED_STATUSES: readonly string[] = ["queued", "running", "failed"];

/** 依過去的紀錄推估的費用；沒有可以參考的紀錄時各項是 null。 */
export interface CostEstimate {
  /** 用到 token 上限時大約多少（美元）。 */
  atTokenLimit: number | null;
  /** 平均每個 Setup 大約多少（美元）。 */
  perSetup: number | null;
}

function sum(values: readonly number[]): number {
  return values.reduce((total, value) => total + value, 0);
}

function ratio(numerator: number, denominator: number): number | null {
  return denominator > 0 && numerator > 0 ? numerator / denominator : null;
}

/**
 * 只參考同一個模型、有估計費用的紀錄。
 * 每個 Setup 的費用再限定同一種 Agent 分工，而且已經做完、知道有幾個 Setup。
 */
export function estimateCost(
  records: readonly CostRecord[],
  { model, pipeline, tokenLimit }: { model: string | null; pipeline: string; tokenLimit: number },
): CostEstimate {
  const costOf = (record: CostRecord) => record.estimated_cost_usd ?? 0;
  const comparable = records.filter(
    (record) => !record.is_simulated && record.model === model && costOf(record) > 0,
  );
  const perToken = ratio(sum(comparable.map(costOf)), sum(comparable.map(totalTokens)));
  const finished = comparable.filter(
    (record) =>
      record.pipeline === pipeline &&
      (record.setup_count ?? 0) > 0 &&
      !UNFINISHED_STATUSES.includes(record.status),
  );
  const setups = sum(finished.map((record) => record.setup_count ?? 0));

  return {
    atTokenLimit: perToken === null ? null : perToken * tokenLimit,
    perSetup: ratio(sum(finished.map(costOf)), setups),
  };
}

export function describeEstimate({ atTokenLimit, perSetup }: CostEstimate): string {
  const parts = [
    perSetup === null ? null : `每個 Setup 平均約 ${formatUsd(perSetup)}`,
    atTokenLimit === null ? null : `用到 token 上限時約 ${formatUsd(atTokenLimit)}`,
  ].filter((part) => part !== null);
  return parts.length === 0
    ? "還沒有同一個模型的費用紀錄可以參考；最多用到上面的 token 上限。"
    : `依過去的紀錄推估：${parts.join("，")}。實際費用以供應商的帳單為準。`;
}

/** 百萬 token 為單位的說明，讓上限好讀：`3 百萬 token`。 */
export function describeTokenLimit(limit: number): string {
  return limit >= TOKENS_PER_MILLION
    ? `${formatCount(limit)}（${limit / TOKENS_PER_MILLION} 百萬）`
    : formatCount(limit);
}
