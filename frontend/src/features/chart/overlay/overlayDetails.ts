import { formatDecimal, formatUtcMinute } from "@/lib/format";
import type {
  DealingRange,
  Direction,
  LiquidityLevel,
  SessionCategory,
  StructureBreak,
  Swing,
  TradingSession,
  Zone,
} from "@/types/analysis";

import { formatPrice } from "../chartFormat";
import type { OverlayItem } from "./overlayItems";
import { itemEvidence, type EvidenceScope, type ItemEvidence } from "./patternEvidence";
import { describeSetup } from "./setupDetails";

/** 明細裡的一項：名稱與已經格式化好的值。 */
export interface DetailFact {
  label: string;
  value: string;
}

/** 一個標記的明細。 */
export interface OverlayDetail {
  /** 清單裡用來區分各筆的 key。 */
  key: string;
  /** 概念名稱，例如 `Bearish FVG`。 */
  concept: string;
  /** 時間與價格。 */
  rows: readonly DetailFact[];
  /** 判斷依據：後端回傳的旗標，名稱就是 API 的欄位名稱。 */
  basis: readonly DetailFact[];
  /** 目前的狀態與狀態改變的時間；事件型的標記沒有狀態。 */
  status: readonly DetailFact[];
  /**
   * 成立之後才發生的事（事後資訊）：Setup 的標籤與失效。只有 Setup 有這一段；
   * 畫面上必須另外標示，不可以與成立當下已知的內容混在一起。
   */
  hindsight?: readonly DetailFact[];
  /** 這種型態的歷史證據；只是描述、不預測走勢的標記沒有。 */
  evidence?: ItemEvidence;
}

const PERCENT_SCALE = 100;
/** 百分比保留一位小數。 */
const PERCENT_ROUNDING = 10;

const DIRECTION_NAMES: Record<Direction, string> = { bullish: "Bullish", bearish: "Bearish" };
const BREAK_NAMES: Record<StructureBreak["kind"], string> = { bos: "BOS", choch: "CHoCH", mss: "MSS" };
const ZONE_NAMES: Record<Zone["kind"], string> = {
  fvg: "FVG",
  inverse_fvg: "Inverse FVG",
  order_block: "Order Block",
  breaker: "Breaker",
};
const SIDE_NAMES: Record<LiquidityLevel["side"], string> = {
  buy_side: "Buy-side Liquidity",
  sell_side: "Sell-side Liquidity",
};

const SESSION_CATEGORY_NAMES: Record<SessionCategory, string> = {
  session: "交易時段",
  killzone: "Kill Zone",
  macro: "Macro",
};

type FactValue = string | number | boolean | null | undefined;

function fact(label: string, value: FactValue): DetailFact[] {
  if (value === null || value === undefined) {
    return [];
  }
  if (typeof value === "boolean") {
    return [{ label, value: value ? "是" : "否" }];
  }
  return [{ label, value: String(value) }];
}

/** 時間欄位；還沒發生（null）的不列出。 */
function timeFact(label: string, isoTime: string | null): DetailFact[] {
  return isoTime === null ? [] : [{ label, value: formatUtcMinute(isoTime) }];
}

function formatPercent(ratio: number): string {
  const percent = Math.round(ratio * PERCENT_SCALE * PERCENT_ROUNDING) / PERCENT_ROUNDING;
  return `${formatDecimal(percent)}%`;
}

function formatRange(low: number, high: number, precision: number | null): string {
  return `${formatPrice(low, precision)} – ${formatPrice(high, precision)}`;
}

/** 每一筆結果都有的兩個時間：發生在哪一根 K 線、什麼時候才確認。 */
function timeRows(entry: { candle_time: string; confirmed_at: string }): DetailFact[] {
  return [
    { label: "發生時間", value: formatUtcMinute(entry.candle_time) },
    { label: "確認時間", value: formatUtcMinute(entry.confirmed_at) },
  ];
}

function describeSwing(swing: Swing, precision: number | null): OverlayDetail {
  return {
    key: `swing:${swing.scope}:${swing.kind}:${swing.candle_time}`,
    concept: swing.kind === "high" ? "Swing High" : "Swing Low",
    rows: [...timeRows(swing), { label: "價格", value: formatPrice(swing.price, precision) }],
    basis: [...fact("scope", swing.scope), ...fact("label", swing.label)],
    status: [],
  };
}

function describeBreak(structureBreak: StructureBreak, precision: number | null): OverlayDetail {
  const { kind, scope, direction, candle_time: candleTime } = structureBreak;
  return {
    key: `break:${kind}:${scope}:${direction}:${candleTime}`,
    concept: `${DIRECTION_NAMES[direction]} ${BREAK_NAMES[kind]}`,
    rows: [
      ...timeRows(structureBreak),
      { label: "被突破的價位", value: formatPrice(structureBreak.level, precision) },
    ],
    basis: [
      ...fact("scope", scope),
      ...fact("trend_before", structureBreak.trend_before),
      ...fact("with_displacement", structureBreak.with_displacement),
      ...fact("after_sweep", structureBreak.after_sweep),
      ...timeFact("level_time", structureBreak.level_time),
    ],
    status: [],
  };
}

function describeZone(zone: Zone, precision: number | null): OverlayDetail {
  return {
    key: `zone:${zone.id}`,
    concept: `${DIRECTION_NAMES[zone.direction]} ${ZONE_NAMES[zone.kind]}`,
    rows: [
      ...timeRows(zone),
      { label: "價格區間", value: formatRange(zone.bottom, zone.top, precision) },
    ],
    basis: [
      ...fact("with_displacement", zone.with_displacement),
      ...fact("scope", zone.scope),
      ...fact("break_kind", zone.break_kind),
      ...fact("with_fvg", zone.with_fvg),
      ...fact("origin_zone_id", zone.origin_zone_id),
      ...fact("invalidation_price", formatPrice(zone.invalidation_price, precision)),
    ],
    status: [
      ...fact("status", zone.status),
      ...fact("fill_ratio", zone.fill_ratio === null ? null : formatPercent(zone.fill_ratio)),
      ...timeFact("mitigated_at", zone.mitigated_at),
      ...timeFact("filled_at", zone.filled_at),
      ...timeFact("invalidated_at", zone.invalidated_at),
      ...timeFact("expired_at", zone.expired_at),
    ],
  };
}

/** 由多個相近的高（低）點組成的價位是一段價格帶，其餘是單一價格。 */
function levelPriceRow(level: LiquidityLevel, precision: number | null): DetailFact {
  return level.lower === level.upper
    ? { label: "價格", value: formatPrice(level.price, precision) }
    : { label: "價格區間", value: formatRange(level.lower, level.upper, precision) };
}

function describeLevel(level: LiquidityLevel, precision: number | null): OverlayDetail {
  return {
    key: `level:${level.id}`,
    concept: `${SIDE_NAMES[level.side]}（${level.label}）`,
    rows: [...timeRows(level), levelPriceRow(level, precision)],
    basis: [
      ...fact("kind", level.kind),
      ...fact("scope", level.scope),
      ...fact("touches", level.touches),
    ],
    status: [
      ...fact("status", level.status),
      ...timeFact("raided_at", level.raided_at),
      ...timeFact("swept_at", level.swept_at),
    ],
  };
}

function describeDealingRange(range: DealingRange, precision: number | null): OverlayDetail {
  const swingPrice = (price: number, isoTime: string) =>
    `${formatPrice(price, precision)}（${formatUtcMinute(isoTime)}）`;
  const [oteLow, oteHigh] = [range.ote_low, range.ote_high].sort((a, b) => a - b);
  return {
    key: `dealing-range:${range.confirmed_at}`,
    concept: "Dealing Range",
    rows: [
      { label: "確認時間", value: formatUtcMinute(range.confirmed_at) },
      { label: "價格區間", value: formatRange(range.low, range.high, precision) },
    ],
    basis: [
      ...fact("direction", range.direction),
      ...fact("high", swingPrice(range.high, range.high_time)),
      ...fact("low", swingPrice(range.low, range.low_time)),
      ...fact("equilibrium", formatPrice(range.equilibrium, precision)),
      ...fact("ote", formatRange(oteLow, oteHigh, precision)),
    ],
    status: [],
  };
}

/** 時段是事後才知道的統計（期間的高低點），沒有判斷依據，也沒有會變動的狀態。 */
function describeSession(session: TradingSession, precision: number | null): OverlayDetail {
  return {
    key: `session:${session.name}:${session.start_time}`,
    concept: `${SESSION_CATEGORY_NAMES[session.category]} ${session.name}`,
    rows: [
      { label: "類別", value: session.category },
      { label: "開始時間", value: formatUtcMinute(session.start_time) },
      { label: "結束時間", value: formatUtcMinute(session.end_time) },
      { label: "確認時間", value: formatUtcMinute(session.confirmed_at) },
      { label: "High", value: formatPrice(session.high, precision) },
      { label: "Low", value: formatPrice(session.low, precision) },
    ],
    basis: [],
    status: [],
  };
}

function describeItem(
  item: OverlayItem,
  pricePrecision: number | null,
): OverlayDetail {
  switch (item.kind) {
    case "swing":
      return describeSwing(item.swing, pricePrecision);
    case "break":
      return describeBreak(item.structureBreak, pricePrecision);
    case "zone":
      return describeZone(item.zone, pricePrecision);
    case "level":
      return describeLevel(item.level, pricePrecision);
    case "dealingRange":
      return describeDealingRange(item.range, pricePrecision);
    case "session":
      return describeSession(item.session, pricePrecision);
    case "setup":
      return describeSetup(item.setup, pricePrecision);
  }
}

/**
 * 一個標記的明細：概念名稱、發生與確認的時間、價格、判斷依據與狀態；Setup 另外有事後資訊。
 *
 * @param pricePrecision 價格的小數位數；合約規格還沒同步時為 null，照實顯示後端回傳的數值。
 * @param scope 圖上的標的與時間框架，決定有沒有檢驗過的數字
 */
export function describeOverlayItem(
  item: OverlayItem,
  pricePrecision: number | null,
  scope: EvidenceScope,
): OverlayDetail {
  const detail = describeItem(item, pricePrecision);
  const evidence = itemEvidence(item, scope);
  return evidence === null ? detail : { ...detail, evidence };
}
