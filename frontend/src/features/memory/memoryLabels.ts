import type { SelectOption } from "@/components/SelectField";
import { presentOutcome } from "@/features/agents/agentLabels";
import { describePaperExitReason, describeSignalAction } from "@/features/paperTrading/paperLabels";
import { describeOutcome } from "@/lib/setupLabels";
import type { MemoryEpisode } from "@/types/memory";

/** 案例的來源。 */
export const ORIGIN_OPTIONS: readonly SelectOption<string>[] = [
  { value: "paper", label: "模擬交易" },
  { value: "review", label: "LLM 審查" },
];
const PAPER = "paper";

type Origin = Pick<MemoryEpisode, "origin">;

export function describeOrigin(code: string): string {
  return ORIGIN_OPTIONS.find(({ value }) => value === code)?.label ?? code;
}

/** 當時的決定：模擬交易是買賣的動作，審查是 LLM 的結論。 */
export function describeEpisodeDecision({
  origin,
  decision,
}: Origin & { decision: string }): string {
  return origin === PAPER ? describeSignalAction(decision) : presentOutcome(decision).label;
}

/** 後來的結果：模擬交易是怎麼出場的，審查是照計畫下單會怎麼結束。 */
export function describeEpisodeOutcome({ origin, outcome }: Origin & { outcome: string }): string {
  return origin === PAPER ? describePaperExitReason(outcome) : describeOutcome(outcome);
}
