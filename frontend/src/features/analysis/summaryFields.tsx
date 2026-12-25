import type { ReactNode } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE, formatUtcMinute } from "@/lib/format";
import type { TimeframeSummary } from "@/types/analysis";

import {
  describePremiumDiscount,
  describeStructure,
  presentDirection,
} from "./snapshot";

/** 「最近」的範圍內沒有發生這件事。和「還不知道」（破折號）是兩回事。 */
const NONE_LABEL = "無";

/** 後端回報「有」，但沒有說明是哪一種時顯示的文字。 */
const PRESENT_LABEL = "有";

const UNKNOWN = <span className="text-muted">{EMPTY_VALUE}</span>;
const NONE = <span className="text-muted">{NONE_LABEL}</span>;

function renderDirection(code: string | null, fallback: ReactNode): ReactNode {
  const presentation = presentDirection(code);
  return presentation === null ? fallback : <StatusBadge {...presentation} />;
}

function renderText(text: string | null): ReactNode {
  return text === null ? UNKNOWN : <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

/** 摘要裡的一個欄位：名稱，以及怎麼把值畫出來。 */
export interface SummaryField {
  id: string;
  header: string;
  render: (summary: TimeframeSummary) => ReactNode;
}

/**
 * 分析摘要的欄位（定義見 SMC_RULES.md 第 10.1 節），快照表格與單一分析的明細共用。
 * 趨勢、結構、Premium / Discount 是「狀態」：還不知道時顯示破折號。
 * Sweep、MSS、Displacement、FVG 是「最近有沒有發生」：沒有時顯示「無」。
 */
export const SUMMARY_FIELDS: readonly SummaryField[] = [
  {
    id: "bias",
    header: "偏向 Bias",
    render: (summary) => renderDirection(summary.bias, UNKNOWN),
  },
  {
    id: "internal_trend",
    header: "內部趨勢",
    render: (summary) => renderDirection(summary.internal_trend, UNKNOWN),
  },
  {
    id: "structure",
    header: "結構",
    render: (summary) => renderText(describeStructure(summary.structure)),
  },
  {
    id: "premium_discount",
    header: "Premium / Discount",
    render: (summary) => renderText(describePremiumDiscount(summary)),
  },
  {
    id: "sweep",
    header: "Sweep",
    render: (summary) =>
      summary.liquidity_sweep ? renderText(summary.sweep_type ?? PRESENT_LABEL) : NONE,
  },
  {
    id: "mss",
    header: "MSS",
    render: (summary) => renderDirection(summary.mss, NONE),
  },
  {
    id: "displacement",
    header: "Displacement",
    render: (summary) => renderDirection(summary.displacement, NONE),
  },
  {
    id: "fvg",
    header: "FVG",
    render: (summary) =>
      summary.fvg ? renderDirection(summary.fvg_type, renderText(PRESENT_LABEL)) : NONE,
  },
  {
    id: "active_sessions",
    header: "進行中時段",
    render: (summary) =>
      summary.active_sessions.length === 0 ? NONE : renderText(summary.active_sessions.join(", ")),
  },
];

/** 摘要所描述的時刻：最後一根已處理 K 線的收盤時間。 */
export function renderAsOf(asOf: string | null): ReactNode {
  return renderText(asOf === null ? null : formatUtcMinute(asOf));
}
