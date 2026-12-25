/** 後端代碼對應的名稱。SMC / ICT 的術語保留英文；沒有對應的代碼（後端之後新增的）直接顯示代碼本身。 */

/** `result_counts` 各類結果的名稱，順序就是畫面上的順序。 */
export const RESULT_COUNT_LABELS: Readonly<Record<string, string>> = {
  swing_points: "Swing",
  market_structures: "結構突破",
  displacements: "Displacement",
  fair_value_gaps: "FVG",
  order_blocks: "Order Block",
  liquidity_zones: "流動性價位",
  liquidity_events: "流動性事件",
  premium_discount_zones: "Dealing Range",
  trading_sessions: "交易時段",
  opening_prices: "開盤價",
};

export const PREMIUM_DISCOUNT_LABELS: Readonly<Record<string, string>> = {
  premium: "Premium",
  discount: "Discount",
  equilibrium: "Equilibrium",
};

export function labelFor(labels: Readonly<Record<string, string>>, code: string): string {
  return labels[code] ?? code;
}
