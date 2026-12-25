/** K 線圖上可以個別開關的分析圖層。 */
export const OVERLAY_LAYERS = [
  "swings",
  "breaks",
  "fvg",
  "orderBlocks",
  "liquidity",
  "premiumDiscount",
  "sessions",
  "killzones",
] as const;

export type OverlayLayer = (typeof OVERLAY_LAYERS)[number];

export const OVERLAY_LAYER_LABELS: Record<OverlayLayer, string> = {
  swings: "Swing",
  breaks: "BOS / CHoCH / MSS",
  fvg: "FVG",
  orderBlocks: "Order Block / Breaker",
  liquidity: "流動性",
  premiumDiscount: "Premium / Discount",
  sessions: "交易時段 Session",
  killzones: "Kill Zone / Macro",
};

/** 每個圖層在圖上長什麼樣子，顯示在圖表上方的圖例裡。 */
export const OVERLAY_LAYER_LEGENDS: Record<OverlayLayer, string> = {
  swings: "Swing：圓點標在 Swing High 的上方、Swing Low 的下方，文字是它的標籤（HH、HL、LH、LL、EQH、EQL）。",
  breaks:
    "BOS 是箭頭、CHoCH 是圓點、MSS 是方塊，標在突破的那一根 K 線上；i 開頭的是 internal 結構，虛線是被突破的價位。",
  fvg: "FVG 是沒有外框的色塊，IFVG（Inverse FVG）有虛線外框；顏色越淡表示已經被觸及或失效。",
  orderBlocks: "OB（Order Block）是實線外框的色塊，BRK（Breaker）是虛線外框。",
  liquidity: "流動性價位是點狀的水平線，畫到被取走的那一根 K 線為止，文字是它的標籤。",
  premiumDiscount:
    "DR High 與 DR Low 是 Dealing Range 的高低點，EQ 是 Equilibrium（以上是 Premium、以下是 Discount），OTE 是色帶。",
  sessions:
    "交易時段是淡色的方框：橫向從時段開始到結束，縱向從時段的最低價到最高價，名稱標在方框上緣的外側" +
    "（方框太窄時不寫名稱，點選方框可以看明細）。只畫已經結束的時段；進行中的時段要等結束後才會出現。",
  killzones:
    "Kill Zone 與 Macro 時間窗也是方框，顏色各不相同：Kill Zone 的名稱標在上緣內側，Macro 的標在下緣內側" +
    "（太窄時同樣不寫）。同樣只畫已經結束的。",
};

/** 預設只開結構突破與價格區域：全部打開時標記太多，反而看不出重點。 */
export const DEFAULT_OVERLAY_LAYERS: readonly OverlayLayer[] = ["breaks", "fvg", "orderBlocks"];

/** 依照載入的 K 線範圍查詢的結果來源；一個來源可以供應多個圖層。 */
export const OVERLAY_SOURCES = ["structure", "fvg", "orderBlocks", "liquidity", "sessions"] as const;

export type OverlaySource = (typeof OVERLAY_SOURCES)[number];

export const OVERLAY_SOURCE_LABELS: Record<OverlaySource, string> = {
  structure: "市場結構",
  fvg: "FVG",
  orderBlocks: "Order Block / Breaker",
  liquidity: "流動性",
  sessions: "交易時段",
};

/**
 * 每個圖層的資料來自哪一個查詢。
 * Premium / Discount 只需要最新的一筆 Dealing Range，它跟著「找出最新完成的分析」那次查詢一起回來。
 */
const LAYER_SOURCES: Record<OverlayLayer, OverlaySource | null> = {
  swings: "structure",
  breaks: "structure",
  fvg: "fvg",
  orderBlocks: "orderBlocks",
  liquidity: "liquidity",
  premiumDiscount: null,
  sessions: "sessions",
  killzones: "sessions",
};

/** 開啟的圖層需要哪些查詢，不重複、順序固定。關掉的圖層不會發出請求。 */
export function listNeededSources(layers: readonly OverlayLayer[]): OverlaySource[] {
  const needed = new Set(layers.map((layer) => LAYER_SOURCES[layer]));
  return OVERLAY_SOURCES.filter((source) => needed.has(source));
}
