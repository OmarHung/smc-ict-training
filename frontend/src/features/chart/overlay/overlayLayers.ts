/** 來自規則分析（最新完成的那一次分析）的圖層。 */
export const ANALYSIS_LAYERS = [
  "swings",
  "breaks",
  "fvg",
  "orderBlocks",
  "liquidity",
  "premiumDiscount",
  "sessions",
  "killzones",
] as const;

/**
 * 交易 Setup 的圖層。資料來自資料集（最新建好、包含這個標的的版本），不是來自分析，
 * 所以沒有完成的分析時它照樣可以開。
 */
export const SETUP_LAYER = "setups";

/** K 線圖上可以個別開關的所有圖層。 */
export const OVERLAY_LAYERS = [...ANALYSIS_LAYERS, SETUP_LAYER] as const;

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
  setups: "Setup",
};

/** 每個圖層在圖上長什麼樣子，顯示在圖表上方的圖例裡。 */
export const OVERLAY_LAYER_LEGENDS: Record<OverlayLayer, string> = {
  swings: "Swing：圓點標在 Swing High 的上方、Swing Low 的下方，文字是它的標籤（HH、HL、LH、LL、EQH、EQL）。",
  breaks:
    "BOS 是箭頭、CHoCH 是圓點、MSS 是方塊，標在突破的那一根 K 線上；i 開頭的是 internal 結構，虛線是被突破的價位。" +
    "★ 是通過歷史檢驗的型態（1H、4H 圖上帶 Displacement 的外部 BOS），其他的都還沒有證實能預測後續走勢。",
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
  setups:
    "Setup：淡色的色塊是進場區域，實線是進場價（Entry），紅色虛線是停損（SL），綠色虛線是停利（TP）；" +
    "從 Setup 成立之後的第一根 K 線畫到結果確定（出場、取消或到期）的那一根。" +
    "線畫到哪裡為止是成立之後才知道的事，成立當下只有這四個價位。",
};

/**
 * 預設只開結構突破與價格區域：全部打開時標記太多，反而看不出重點。
 * Setup 預設關閉：它的每一筆都是四條橫跨多根 K 線的線，而且還沒有資料集的標的不需要為它發出請求。
 */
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
 * Setup 不是分析的結果，由自己的查詢取得（`useSetupOverlay`）。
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
  setups: null,
};

/** 開啟的圖層需要哪些查詢，不重複、順序固定。關掉的圖層不會發出請求。 */
export function listNeededSources(layers: readonly OverlayLayer[]): OverlaySource[] {
  const needed = new Set(layers.map((layer) => LAYER_SOURCES[layer]));
  return OVERLAY_SOURCES.filter((source) => needed.has(source));
}
