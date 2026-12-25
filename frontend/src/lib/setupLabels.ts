/**
 * Setup 與標籤的代碼對應的名稱，K 線圖與資料集頁共用。
 * 專有名詞保留英文；沒有對應的代碼（後端之後新增的）直接顯示代碼本身。
 */

const DIRECTION_LABELS: Readonly<Record<string, string>> = {
  long: "做多 Long",
  short: "做空 Short",
};

/** 標籤的結果（backend 的 LabelOutcome）。 */
const OUTCOME_LABELS: Readonly<Record<string, string>> = {
  tp_first: "先到停利 TP first",
  sl_first: "先到停損 SL first",
  time_expired: "持有到期 Time expired",
  cancelled: "未成交取消 Cancelled",
  invalid_setup: "計畫無效 Invalid",
  incomplete: "結果未知 Incomplete",
};

/** 結果是依據什麼判定的（backend 的 LabelResolution）。 */
const RESOLUTION_LABELS: Readonly<Record<string, string>> = {
  bar: "單根 K 線",
  lower_timeframe: "小週期",
  conservative_same_bar: "保守假設（同一根 K 線，視為停損）",
  time_limit: "持有到期",
  not_filled: "沒有成交",
  target_before_entry: "成交前先到停利",
  invalid_plan: "計畫無效",
  insufficient_data: "資料不足",
};

const SPLIT_LABELS: Readonly<Record<string, string>> = {
  train: "訓練 Train",
  validation: "驗證 Validation",
  test: "測試 Test",
  purged: "剔除 Purged",
};

function labelFor(labels: Readonly<Record<string, string>>, code: string): string {
  return labels[code] ?? code;
}

export function describeDirection(code: string): string {
  return labelFor(DIRECTION_LABELS, code);
}

export function describeOutcome(code: string): string {
  return labelFor(OUTCOME_LABELS, code);
}

export function describeResolution(code: string): string {
  return labelFor(RESOLUTION_LABELS, code);
}

export function describeSplit(code: string): string {
  return labelFor(SPLIT_LABELS, code);
}
