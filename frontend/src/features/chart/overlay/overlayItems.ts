import type {
  DealingRange,
  Liquidity,
  LiquidityLevel,
  SessionCategory,
  Sessions,
  Structure,
  StructureBreak,
  Swing,
  TradingSession,
  Zone,
} from "@/types/analysis";
import type { Setup } from "@/types/dataset";

import type { OverlayLayer } from "./overlayLayers";

/** 疊加用到的分析結果；還沒取得（或沒有開啟那個圖層）的部分是 null。 */
export interface OverlayData {
  structure: Structure | null;
  fairValueGaps: readonly Zone[] | null;
  orderBlocks: readonly Zone[] | null;
  liquidity: Liquidity | null;
  /** 分析結束時生效的 Dealing Range；這次分析還沒有 Dealing Range 時為 null。 */
  dealingRange: DealingRange | null;
  /** 已經結束的時段與開盤價；開盤價目前沒有畫在圖上。 */
  sessions: Sessions | null;
}

export const EMPTY_OVERLAY_DATA: OverlayData = {
  structure: null,
  fairValueGaps: null,
  orderBlocks: null,
  liquidity: null,
  dealingRange: null,
  sessions: null,
};

/** 畫時段方框的兩個圖層。 */
export type SessionLayer = "sessions" | "killzones";

/** 圖上的一個標記，連同它所屬的圖層。繪圖與點選的命中判定用的是同一份清單。 */
export type OverlayItem =
  | { kind: "swing"; layer: "swings"; swing: Swing }
  | { kind: "break"; layer: "breaks"; structureBreak: StructureBreak }
  | { kind: "zone"; layer: "fvg" | "orderBlocks"; zone: Zone }
  | { kind: "level"; layer: "liquidity"; level: LiquidityLevel }
  | { kind: "dealingRange"; layer: "premiumDiscount"; range: DealingRange }
  | { kind: "session"; layer: SessionLayer; session: TradingSession }
  | { kind: "setup"; layer: "setups"; setup: Setup };

const EXTERNAL_SCOPE = "external";

/**
 * 外部結構的 Swing（以及由它產生的流動性價位）同時也會被回報成內部結構的一筆。
 * 同一個位置只留外部的那一筆，圖上才不會有兩個重疊的標記。
 */
function dropInternalDuplicates<Entry extends { scope: string | null }>(
  entries: readonly Entry[],
  keyOf: (entry: Entry) => string,
): Entry[] {
  const externalKeys = new Set(
    entries.filter((entry) => entry.scope === EXTERNAL_SCOPE).map(keyOf),
  );
  return entries.filter(
    (entry) => entry.scope === EXTERNAL_SCOPE || !externalKeys.has(keyOf(entry)),
  );
}

function breakKey(structureBreak: StructureBreak): string {
  return `${structureBreak.candle_time}:${structureBreak.direction}:${structureBreak.scope}`;
}

/** MSS 是條件更嚴格的 CHoCH，後端兩筆都回報；圖上只留 MSS。 */
function dropShiftedChochs(breaks: readonly StructureBreak[]): StructureBreak[] {
  const shiftKeys = new Set(breaks.filter((entry) => entry.kind === "mss").map(breakKey));
  return breaks.filter((entry) => entry.kind !== "choch" || !shiftKeys.has(breakKey(entry)));
}

function listSwings(structure: Structure | null): OverlayItem[] {
  const swings = dropInternalDuplicates(
    structure?.swings ?? [],
    (swing) => `${swing.kind}:${swing.candle_time}:${swing.price}`,
  );
  return swings.map((swing) => ({ kind: "swing", layer: "swings", swing }));
}

function listBreaks(structure: Structure | null): OverlayItem[] {
  return dropShiftedChochs(structure?.breaks ?? []).map((structureBreak) => ({
    kind: "break",
    layer: "breaks",
    structureBreak,
  }));
}

function listZones(zones: readonly Zone[] | null, layer: "fvg" | "orderBlocks"): OverlayItem[] {
  return (zones ?? []).map((zone) => ({ kind: "zone", layer, zone }));
}

function listLevels(liquidity: Liquidity | null): OverlayItem[] {
  const levels = dropInternalDuplicates(
    liquidity?.levels ?? [],
    (level) => `${level.side}:${level.kind}:${level.candle_time}:${level.price}`,
  );
  return levels.map((level) => ({ kind: "level", layer: "liquidity", level }));
}

function listDealingRange(range: DealingRange | null): OverlayItem[] {
  return range === null ? [] : [{ kind: "dealingRange", layer: "premiumDiscount", range }];
}

/** 每一類時段畫在哪一個圖層。依類別決定，不看名稱：名稱是分析的設定裡自訂的。 */
const SESSION_CATEGORY_LAYERS: Record<SessionCategory, SessionLayer> = {
  session: "sessions",
  killzone: "killzones",
  macro: "killzones",
};

function listSessions(sessions: Sessions | null, layer: SessionLayer): OverlayItem[] {
  return (sessions?.sessions ?? [])
    .filter((session) => SESSION_CATEGORY_LAYERS[session.category] === layer)
    .map((session) => ({ kind: "session", layer, session }));
}

/** 每個分析圖層有哪些標記；順序就是圖層的順序。 */
const LAYER_ITEMS: Array<[OverlayLayer, (data: OverlayData) => OverlayItem[]]> = [
  ["swings", (data) => listSwings(data.structure)],
  ["breaks", (data) => listBreaks(data.structure)],
  ["fvg", (data) => listZones(data.fairValueGaps, "fvg")],
  ["orderBlocks", (data) => listZones(data.orderBlocks, "orderBlocks")],
  ["liquidity", (data) => listLevels(data.liquidity)],
  ["premiumDiscount", (data) => listDealingRange(data.dealingRange)],
  ["sessions", (data) => listSessions(data.sessions, "sessions")],
  ["killzones", (data) => listSessions(data.sessions, "killzones")],
];

/**
 * 已開啟的分析圖層要呈現的標記，重複回報的已經合併。關掉的圖層不會出現在清單裡。
 * Setup 不是分析的結果，不在這份清單裡，由 `listSetupItems` 另外列出。
 */
export function listOverlayItems(data: OverlayData, layers: readonly OverlayLayer[]): OverlayItem[] {
  return LAYER_ITEMS.filter(([layer]) => layers.includes(layer)).flatMap(([, list]) => list(data));
}

/** Setup 圖層的標記：一筆 Setup 一個，順序與後端回傳的相同（由舊到新）。 */
export function listSetupItems(setups: readonly Setup[]): OverlayItem[] {
  return setups.map((setup) => ({ kind: "setup", layer: "setups", setup }));
}
