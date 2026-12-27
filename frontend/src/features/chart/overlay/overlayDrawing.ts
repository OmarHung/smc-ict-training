import type {
  DealingRange,
  LiquidityLevel,
  SessionCategory,
  StructureBreak,
  Swing,
  TradingSession,
  Zone,
} from "@/types/analysis";

import { findBarAtOpen, findStartIndex, toEpochSeconds, type BarLookup } from "./barLookup";
import type { OverlayItem } from "./overlayItems";
import {
  resolveDealingRangeSpan,
  resolveLevelSpan,
  resolveSessionSpan,
  resolveZoneSpan,
} from "./overlaySpans";
import { evidenceSuffix, type EvidenceScope } from "./patternEvidence";
import { drawSetup } from "./setupDrawing";

/** Setup 的三種價位各有一個色調：進場、停損、停利。 */
export type SetupTone = "entry" | "stopLoss" | "takeProfit";

/**
 * 標記的色調；實際的顏色在附加到圖表時才由圖表的主題決定。
 * 時段沒有多空方向，依類別（`session`、`killzone`、`macro`）各有一個色調。
 */
export type OverlayTone = "bullish" | "bearish" | "neutral" | SessionCategory | SetupTone;

export type LineStyle = "solid" | "dashed" | "dotted";

/** 矩形的標籤寫在哪裡：上緣的外側、上緣的內側、下緣的內側（都靠左），或上緣內側靠右。 */
export type LabelPosition = "above" | "top" | "bottom" | "topRight";

/** 標在某一根 K 線上方或下方的記號。 */
export interface OverlayMarker {
  /** 那一根 K 線的開盤時間（UTC epoch 秒）。 */
  time: number;
  position: "aboveBar" | "belowBar";
  shape: "arrowUp" | "arrowDown" | "circle" | "square";
  tone: OverlayTone;
  text: string;
  /** 相對於圖表預設記號大小的倍數。 */
  size: number;
  /** 文字擠在一起時先留哪一個：數字大的優先。 */
  textPriority: number;
}

/** 價格區域：橫跨幾根 K 線的矩形。 */
export interface OverlayRect {
  fromIndex: number;
  toIndex: number;
  top: number;
  bottom: number;
  tone: OverlayTone;
  fillAlpha: number;
  /** 外框的線型；null 表示沒有外框。 */
  outline: LineStyle | null;
  label: string;
  labelPosition: LabelPosition;
}

/** 水平線段：某個價位從哪一根 K 線畫到哪一根。 */
export interface OverlaySegment {
  fromIndex: number;
  toIndex: number;
  price: number;
  tone: OverlayTone;
  style: LineStyle;
  label: string;
}

/** 要畫到圖上的所有圖形。 */
export interface OverlayDrawing {
  markers: readonly OverlayMarker[];
  rects: readonly OverlayRect[];
  segments: readonly OverlaySegment[];
}

/** 型態名稱後面要怎麼標示歷史證據；關掉成立率時只留記號。 */
export interface EvidenceDisplay {
  scope: EvidenceScope;
  showsRates: boolean;
}

export const EMPTY_OVERLAY_DRAWING: OverlayDrawing = { markers: [], rects: [], segments: [] };

const SWING_MARKER_SIZE = 0.5;
const BREAK_MARKER_SIZE = 1;
const INTERNAL_SCOPE = "internal";

/** 記號文字的重要性：有 ★、☆ 的突破最重要，其次是外部結構、內部結構，最後是 Swing。 */
const TEXT_PRIORITY = { marked: 3, external: 2, internal: 1, swing: 0 } as const;
const EVIDENCE_MARKS = /[★☆]/;

/** 區域的填色濃度：還有效的最明顯，被觸及過的次之，失效或過期的最淡。 */
const ACTIVE_ZONE_ALPHA = 0.24;
const MITIGATED_ZONE_ALPHA = 0.14;
const ENDED_ZONE_ALPHA = 0.07;
const OTE_BAND_ALPHA = 0.1;
/** 時段的方框只是背景，底色比任何價格區域都淡。 */
const SESSION_BOX_ALPHA = 0.06;

const BREAK_TEXT: Record<StructureBreak["kind"], string> = { bos: "BOS", choch: "CHoCH", mss: "MSS" };

const ZONE_STYLE: Record<Zone["kind"], Pick<OverlayRect, "label" | "outline">> = {
  fvg: { label: "FVG", outline: null },
  inverse_fvg: { label: "IFVG", outline: "dashed" },
  order_block: { label: "OB", outline: "solid" },
  breaker: { label: "BRK", outline: "dashed" },
};

/**
 * 時段的名稱寫在哪裡。不同類別的方框常常重疊（預設設定裡 `london` 與 `london_killzone` 是同一段時間，
 * Macro 又在 Kill Zone 裡面），三個類別各用一個位置，名稱才不會疊在一起。
 */
const SESSION_LABEL_POSITIONS: Record<SessionCategory, LabelPosition> = {
  session: "above",
  killzone: "top",
  macro: "bottom",
};

function drawSwing(swing: Swing, lookup: BarLookup): Partial<OverlayDrawing> {
  if (findBarAtOpen(lookup, swing.candle_time) === null) {
    return {};
  }
  const isHigh = swing.kind === "high";
  const marker: OverlayMarker = {
    time: toEpochSeconds(swing.candle_time),
    position: isHigh ? "aboveBar" : "belowBar",
    shape: "circle",
    tone: "neutral",
    text: swing.label ?? (isHigh ? "SH" : "SL"),
    size: SWING_MARKER_SIZE,
    textPriority: TEXT_PRIORITY.swing,
  };
  return { markers: [marker] };
}

function breakShape(structureBreak: StructureBreak): OverlayMarker["shape"] {
  if (structureBreak.kind === "choch") {
    return "circle";
  }
  if (structureBreak.kind === "mss") {
    return "square";
  }
  return structureBreak.direction === "bullish" ? "arrowUp" : "arrowDown";
}

function breakPriority(structureBreak: StructureBreak, suffix: string): number {
  if (EVIDENCE_MARKS.test(suffix)) {
    return TEXT_PRIORITY.marked;
  }
  return structureBreak.scope === INTERNAL_SCOPE ? TEXT_PRIORITY.internal : TEXT_PRIORITY.external;
}

/** 突破：標在突破的那一根上，另外畫出被突破的價位（從它所屬的 Swing 到突破的那一根）。 */
function drawBreak(
  structureBreak: StructureBreak,
  lookup: BarLookup,
  suffix: string,
): Partial<OverlayDrawing> {
  const breakIndex = findBarAtOpen(lookup, structureBreak.candle_time);
  if (breakIndex === null) {
    return {};
  }
  const { direction, level } = structureBreak;
  const prefix = structureBreak.scope === INTERNAL_SCOPE ? "i" : "";
  const marker: OverlayMarker = {
    time: toEpochSeconds(structureBreak.candle_time),
    position: direction === "bullish" ? "belowBar" : "aboveBar",
    shape: breakShape(structureBreak),
    tone: direction,
    text: `${prefix}${BREAK_TEXT[structureBreak.kind]}${suffix}`,
    size: BREAK_MARKER_SIZE,
    textPriority: breakPriority(structureBreak, suffix),
  };
  const fromIndex = findStartIndex(lookup, structureBreak.level_time) ?? breakIndex;
  const segment: OverlaySegment = {
    fromIndex: Math.min(fromIndex, breakIndex),
    toIndex: breakIndex,
    price: level,
    tone: direction,
    style: "dashed",
    label: "",
  };
  return { markers: [marker], segments: [segment] };
}

function zoneAlpha(status: string): number {
  if (status === "active") {
    return ACTIVE_ZONE_ALPHA;
  }
  return status === "mitigated" ? MITIGATED_ZONE_ALPHA : ENDED_ZONE_ALPHA;
}

function drawZone(zone: Zone, lookup: BarLookup, suffix: string): Partial<OverlayDrawing> {
  const span = resolveZoneSpan(zone, lookup);
  if (span === null) {
    return {};
  }
  const rect: OverlayRect = {
    ...span,
    top: zone.top,
    bottom: zone.bottom,
    tone: zone.direction,
    fillAlpha: zoneAlpha(zone.status),
    outline: ZONE_STYLE[zone.kind].outline,
    label: `${ZONE_STYLE[zone.kind].label}${suffix}`,
    // 左端是形成它的那幾根 K 線，文字會被蓋住；畫到最後一根的區域改寫在右端。
    labelPosition: span.toIndex === lookup.lastIndex ? "topRight" : "top",
  };
  return { rects: [rect] };
}

function drawLevel(level: LiquidityLevel, lookup: BarLookup): Partial<OverlayDrawing> {
  const span = resolveLevelSpan(level, lookup);
  if (span === null) {
    return {};
  }
  const segment: OverlaySegment = {
    ...span,
    price: level.price,
    tone: "neutral",
    style: "dotted",
    label: level.label,
  };
  return { segments: [segment] };
}

/** Dealing Range：高點、低點與 Equilibrium 三條線，OTE 是一塊色帶。 */
function drawDealingRange(range: DealingRange, lookup: BarLookup): Partial<OverlayDrawing> {
  const span = resolveDealingRangeSpan(range, lookup);
  if (span === null) {
    return {};
  }
  const line = (price: number, style: LineStyle, label: string): OverlaySegment => ({
    ...span,
    price,
    tone: "neutral",
    style,
    label,
  });
  const oteBand: OverlayRect = {
    ...span,
    top: Math.max(range.ote_low, range.ote_high),
    bottom: Math.min(range.ote_low, range.ote_high),
    tone: range.direction,
    fillAlpha: OTE_BAND_ALPHA,
    outline: "dashed",
    label: "OTE",
    labelPosition: "top",
  };
  return {
    segments: [
      line(range.high, "solid", "DR High"),
      line(range.low, "solid", "DR Low"),
      line(range.equilibrium, "dashed", "EQ"),
    ],
    rects: [oteBand],
  };
}

/** 時段：橫向是它的 K 線，縱向是期間的最低價到最高價；沒有任何一根 K 線載入時不畫。 */
function drawSession(session: TradingSession, lookup: BarLookup): Partial<OverlayDrawing> {
  const span = resolveSessionSpan(session, lookup);
  if (span === null) {
    return {};
  }
  const box: OverlayRect = {
    ...span,
    top: session.high,
    bottom: session.low,
    tone: session.category,
    fillAlpha: SESSION_BOX_ALPHA,
    outline: "solid",
    label: session.name,
    labelPosition: SESSION_LABEL_POSITIONS[session.category],
  };
  return { rects: [box] };
}

function drawItem(
  item: OverlayItem,
  lookup: BarLookup,
  { scope, showsRates }: EvidenceDisplay,
): Partial<OverlayDrawing> {
  switch (item.kind) {
    case "swing":
      return drawSwing(item.swing, lookup);
    case "break":
      return drawBreak(item.structureBreak, lookup, evidenceSuffix(item, scope, showsRates));
    case "zone":
      return drawZone(item.zone, lookup, evidenceSuffix(item, scope, showsRates));
    case "level":
      return drawLevel(item.level, lookup);
    case "dealingRange":
      return drawDealingRange(item.range, lookup);
    case "session":
      return drawSession(item.session, lookup);
    case "setup":
      return drawSetup(item.setup, lookup);
  }
}

/**
 * 把標記換成圖形，位置對齊載入的 K 線。不在載入範圍內的標記不會產生圖形。
 * 記號依時間由舊到新排列（圖表的要求），同一根 K 線上的維持原本的順序。
 */
export function buildOverlayDrawing(
  items: readonly OverlayItem[],
  lookup: BarLookup,
  evidence: EvidenceDisplay,
): OverlayDrawing {
  const parts = items.map((item) => drawItem(item, lookup, evidence));
  const markers = parts.flatMap((part) => part.markers ?? []);
  return {
    markers: [...markers].sort((a, b) => a.time - b.time),
    rects: parts.flatMap((part) => part.rects ?? []),
    segments: parts.flatMap((part) => part.segments ?? []),
  };
}
