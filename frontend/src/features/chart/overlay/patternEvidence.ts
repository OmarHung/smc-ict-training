import { EMPTY_VALUE, formatCount } from "@/lib/format";
import type { StatusPresentation } from "@/lib/status";
import type { StructureBreak, Zone } from "@/types/analysis";
import type { Timeframe } from "@/types/market";

import type { OverlayItem } from "./overlayItems";
import evidenceFile from "./patternEvidence.json";

/**
 * 型態的歷史成立率與證據（設計見 `docs/concepts/PATTERN_EVIDENCE.md`）。
 * 數字由 `backend/scripts/export_pattern_evidence.py` 從正式檢驗的結果產生，不要手改 JSON。
 * 這裡只決定畫面怎麼標示，不影響偵測。
 */
export type EvidenceLevel = "supported" | "faded" | "unproven";

export type EvidencePattern =
  | "displacement"
  | "bos_displacement"
  | "sweep_mss"
  | "fvg"
  | "order_block"
  | "choch"
  | "sweep"
  | "po3";

/** 一種型態在一個時間框架的統計；比例都是 0～1，`low`～`high` 是 `difference` 的 95% 區間。 */
export interface EvidenceRow {
  timeframe: string;
  pattern: EvidencePattern;
  level: EvidenceLevel;
  count: number;
  hitRate: number;
  randomRate: number;
  difference: number;
  low: number;
  high: number;
  netR: number;
  netRLow: number;
  netRHigh: number;
}

interface EvidenceFile {
  version: string;
  period: { from: string; to: string };
  symbols: readonly string[];
  breakEven: Readonly<Record<string, number>>;
  rows: readonly EvidenceRow[];
}

const EVIDENCE = evidenceFile as EvidenceFile;

/** 圖上是哪一個標的與時間框架；數字只適用於檢驗過的組合。 */
export interface EvidenceScope {
  symbol: string;
  timeframe: Timeframe;
}

export type ItemEvidence =
  | { kind: "tested"; row: EvidenceRow; notes: readonly string[] }
  /** 會被拿來預測走勢，但這個條件沒有檢驗過。 */
  | { kind: "untested" };

export const EVIDENCE_PERIOD = `${EVIDENCE.period.from}～${EVIDENCE.period.to}`;
/** 少於這個次數就加註「次數少」。 */
const FEW_EVENTS = 200;

const LEVEL_MARKS: Record<EvidenceLevel, string> = { supported: "★", faded: "☆", unproven: "" };

const LEVEL_LABELS: Record<EvidenceLevel, string> = {
  supported: "★ 比隨機好",
  faded: "☆ 曾經有效",
  unproven: "沒有證據",
};

/** 比隨機好不等於會賺，所以不用綠色。 */
const LEVEL_TONES: Record<EvidenceLevel, StatusPresentation["tone"]> = {
  supported: "neutral",
  faded: "warning",
  unproven: "muted",
};

export const LEVEL_EXPLANATIONS: Record<EvidenceLevel, string> = {
  supported: "比隨便挑一個時間進場好，但不代表扣成本後會賺",
  faded: "早期檢驗有效，2023 年以後已經不能確認比隨機好",
  unproven: "沒有證據比隨便挑一個時間進場好",
};

export const UNTESTED_TEXT = "沒有數字：這個標的、時間框架或條件沒有檢驗過";

export const PATTERN_LABELS: Record<EvidencePattern, string> = {
  displacement: "Displacement",
  bos_displacement: "外部 BOS 帶 Displacement",
  sweep_mss: "先 Sweep 再 MSS",
  fvg: "FVG（帶 Displacement）",
  order_block: "Order Block",
  choch: "外部 CHoCH",
  sweep: "主要流動性 Sweep",
  po3: "PO3",
};

const STRICTER_RULE_NOTE = "檢驗用的是較嚴格的 protected 規則，和圖上標出來的不完全相同，數字僅供參考。";
const RETURN_NOTE = "成立率從價格第一次回到區域、那根收盤時起算，不是區域剛形成的時候。";

const PATTERN_NOTES: Partial<Record<EvidencePattern, readonly string[]>> = {
  fvg: [RETURN_NOTE],
  order_block: [RETURN_NOTE, STRICTER_RULE_NOTE],
  choch: [STRICTER_RULE_NOTE],
};

const LEVEL_ORDER: Record<EvidenceLevel, number> = { supported: 0, faded: 1, unproven: 2 };

function findBreakPattern(entry: StructureBreak): EvidencePattern | null {
  if (entry.kind === "mss") {
    return entry.after_sweep ? "sweep_mss" : null;
  }
  if (entry.scope !== "external") {
    return null;
  }
  if (entry.kind === "choch") {
    return "choch";
  }
  return entry.with_displacement ? "bos_displacement" : null;
}

function findZonePattern(zone: Zone): EvidencePattern | null {
  if (zone.kind === "order_block") {
    return "order_block";
  }
  return zone.kind === "fvg" && zone.with_displacement === true ? "fvg" : null;
}

/** 這個標的與時間框架檢驗過的型態，證據強的在前；沒有檢驗過時是空的。 */
export function listEvidence({ symbol, timeframe }: EvidenceScope): readonly EvidenceRow[] {
  if (!EVIDENCE.symbols.includes(symbol)) {
    return [];
  }
  return EVIDENCE.rows
    .filter((row) => row.timeframe === timeframe)
    .toSorted((a, b) => LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level] || b.hitRate - a.hitRate);
}

/** 只有「預測後續走勢」的型態才有證據；Swing、價位、時段等是描述，回傳 null。 */
export function itemEvidence(item: OverlayItem, scope: EvidenceScope): ItemEvidence | null {
  if (item.kind !== "break" && item.kind !== "zone") {
    return null;
  }
  const pattern =
    item.kind === "break" ? findBreakPattern(item.structureBreak) : findZonePattern(item.zone);
  const row = listEvidence(scope).find((entry) => entry.pattern === pattern);
  if (row === undefined) {
    return { kind: "untested" };
  }
  return { kind: "tested", row, notes: PATTERN_NOTES[row.pattern] ?? [] };
}

export function isSupported(item: OverlayItem, scope: EvidenceScope): boolean {
  const evidence = itemEvidence(item, scope);
  return evidence?.kind === "tested" && evidence.row.level === "supported";
}

/** 接在圖上型態名稱後面的文字，例如 ` ★ 58%`；沒有檢驗過時是空字串。 */
export function evidenceSuffix(item: OverlayItem, scope: EvidenceScope, showsRates: boolean): string {
  const evidence = itemEvidence(item, scope);
  if (evidence?.kind !== "tested") {
    return "";
  }
  const { level, hitRate } = evidence.row;
  const parts = [LEVEL_MARKS[level], showsRates ? `${Math.round(hitRate * 100)}%` : ""];
  return parts.filter((part) => part !== "").map((part) => ` ${part}`).join("");
}

export function presentLevel({ level }: EvidenceRow): StatusPresentation {
  return { label: LEVEL_LABELS[level], tone: LEVEL_TONES[level] };
}

export function formatRate(value: number | null): string {
  return value === null ? EMPTY_VALUE : `${(value * 100).toFixed(1)}%`;
}

/** 打平大約需要的成立率；沒有檢驗過的時間框架是 null。 */
export function breakEvenRate(timeframe: string): number | null {
  return EVIDENCE.breakEven[timeframe] ?? null;
}

export function formatR(value: number): string {
  const text = Math.abs(value).toFixed(2);
  if (Number(text) === 0) {
    return `${text}R`;
  }
  return `${value > 0 ? "+" : "-"}${text}R`;
}

export function formatRRange({ netRLow, netRHigh }: EvidenceRow): string {
  return `${formatR(netRLow)}～${formatR(netRHigh)}`;
}

/** 扣成本後的結論只看區間，不看平均。 */
export function describeCost({ netRLow, netRHigh }: EvidenceRow): string {
  if (netRLow > 0) {
    return "過去平均有賺";
  }
  return netRHigh < 0 ? "過去平均是賠的" : "不能確認有賺";
}

export function describeCount({ count }: EvidenceRow): string {
  return `${formatCount(count)} 次${count < FEW_EVENTS ? "（次數少）" : ""}`;
}
