import type { Fact } from "@/components/FactList";
import { describeReason } from "@/features/agents/agentLabels";
import { formatOptionalR, formatSignedMoney } from "@/features/backtesting/backtestFormat";
import {
  describeDecisionReason,
  describeSession,
  describeTrend,
  describeVolatility,
} from "@/features/backtesting/backtestLabels";
import { EMPTY_VALUE, formatDecimal, formatUtcMinute } from "@/lib/format";
import { describeDirection } from "@/lib/setupLabels";
import type { MemoryEpisodeDetail } from "@/types/memory";

import { describeEpisodeDecision, describeEpisodeOutcome, describeOrigin } from "./memoryLabels";

function describeEpisodeReason({ origin, decision_reason: reason }: MemoryEpisodeDetail): string {
  if (reason === "all_checks_passed") {
    return "通過所有檢查";
  }
  return origin === "paper" ? describeDecisionReason(reason) : describeReason(reason);
}

/** 決策當時已經知道的。 */
export function listDecisionFacts(episode: MemoryEpisodeDetail): Fact[] {
  const sessions = episode.sessions.map(describeSession).join("、");
  return [
    { label: "來源", value: describeOrigin(episode.origin) },
    { label: "標的", value: `${episode.symbol} ${episode.timeframe}` },
    { label: "型態", value: `${episode.definition}（v${episode.definition_version}）` },
    { label: "方向", value: describeDirection(episode.direction) },
    { label: "決定", value: describeEpisodeDecision(episode) },
    { label: "原因", value: describeEpisodeReason(episode) },
    { label: "決定的時間", value: formatUtcMinute(episode.decision_at) },
    { label: "趨勢", value: episode.trend === null ? EMPTY_VALUE : describeTrend(episode.trend) },
    {
      label: "波動",
      value: episode.volatility === null ? EMPTY_VALUE : describeVolatility(episode.volatility),
    },
    { label: "時段", value: sessions === "" ? EMPTY_VALUE : sessions },
  ];
}

type Formatter = (value: number) => string;

const RESULT_NUMBERS: readonly (readonly [key: string, label: string, format: Formatter])[] = [
  ["gross_r", "R（未扣成本）", formatOptionalR],
  ["mfe_r", "最多曾經賺 MFE", formatOptionalR],
  ["mae_r", "最多曾經虧 MAE", formatOptionalR],
  ["net_pnl", "淨損益", formatSignedMoney],
  ["entry_price", "進場價", formatDecimal],
  ["exit_price", "出場價", formatDecimal],
];
const RESULT_TIMES = [
  ["entry_time", "進場時間"],
  ["exit_time", "出場時間"],
] as const;

/** 事後才知道的。兩種來源記錄的欄位不同，沒有記錄的不列出。 */
export function listResultFacts(episode: MemoryEpisodeDetail): Fact[] {
  const { result } = episode;
  const numbers = RESULT_NUMBERS.flatMap(([key, label, format]) => {
    const value = result[key];
    return typeof value === "number" ? [{ label, value: format(value) }] : [];
  });
  const times = RESULT_TIMES.flatMap(([key, label]) => {
    const value = result[key];
    return typeof value === "string" ? [{ label, value: formatUtcMinute(value) }] : [];
  });
  return [
    { label: "結果", value: describeEpisodeOutcome(episode) },
    { label: "R（扣除成本）", value: formatOptionalR(episode.net_r) },
    ...numbers,
    ...times,
    { label: "結果確定於", value: formatUtcMinute(episode.available_at) },
  ];
}

/** 假設的結果與離線規則做的決定都不能當成真的交易，要明白標出來。 */
export function listEpisodeCaveats(episode: MemoryEpisodeDetail): string[] {
  return [
    ...(episode.is_hypothetical
      ? ["這是假設照計畫下單的結果，不是模擬帳戶裡真的成交過的交易。"]
      : []),
    ...(episode.is_simulated ? ["這個決定是離線規則做的，不是真正的 LLM。"] : []),
  ];
}
