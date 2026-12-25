import type { Sample, Setup, SetupLabel } from "@/types/dataset";

import { EMPTY_VALUE, formatCount, formatDecimal, formatFixed, formatUtcMinute } from "./format";
import {
  describeDirection,
  describeOutcome,
  describeResolution,
  describeSplit,
} from "./setupLabels";

/**
 * Setup 的內容整理成「名稱：值」的清單，K 線圖的標記明細與資料集頁的樣本明細共用。
 *
 * 清單依時間的界線分開：
 * - 成立當下已經知道的：時間、交易計畫、背景、條件、特徵。
 * - 成立之後才發生的（事後資訊）：標籤與失效，只由 `listHindsightFacts` 回傳，
 *   畫面上必須另外標示，不可以與前面的混在一起。
 */

/** 明細裡的一項：名稱與已經格式化好的值。 */
export interface SetupFact {
  label: string;
  value: string;
}

/** 價格怎麼顯示由畫面決定（K 線圖依 tick size，資料集頁照實顯示）。 */
export type PriceFormatter = (price: number) => string;

/** 清單是空的：和「還不知道」（破折號）是兩回事。 */
const NONE_LABEL = "無";

const R_FRACTION_DIGITS = 2;
const LIST_SEPARATOR = "、";
const NOTE_SEPARATOR = "；";

/** 以風險為單位的結果，固定兩位小數並標出正負（例如 `+1.94 R`）。 */
export function formatR(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${formatFixed(value, R_FRACTION_DIGITS)} R`;
}

function listOrNone(items: readonly string[]): string {
  return items.length === 0 ? NONE_LABEL : items.join(LIST_SEPARATOR);
}

/** 值是 null 的項目不列出：那件事沒有發生。 */
function optional<Value>(
  label: string,
  value: Value | null,
  format: (value: Value) => string,
): SetupFact[] {
  return value === null ? [] : [{ label, value: format(value) }];
}

function formatBars(count: number): string {
  return `${formatCount(count)} 根`;
}

/** Setup 成立與到期的時刻。 */
export function listTimingFacts(setup: Setup): SetupFact[] {
  return [
    { label: "成立時間 detected_at", value: formatUtcMinute(setup.detected_at) },
    { label: "到期 expires_at", value: formatUtcMinute(setup.expires_at) },
  ];
}

/**
 * 交易計畫：進場區域、限價單的價位、停損、停利、成立當下的價格與風報比。
 * 回撤型的進場（Order Block Retest、OTE…）停利可能介於進場價與成立時價格之間，這是正常的。
 */
export function listPlanFacts(setup: Setup, formatPrice: PriceFormatter): SetupFact[] {
  const { low, high } = setup.entry_zone;
  return [
    { label: "進場區域 Entry Zone", value: `${formatPrice(low)} – ${formatPrice(high)}` },
    { label: "進場 Entry", value: formatPrice(setup.entry_price) },
    { label: "停損 Stop Loss", value: formatPrice(setup.stop_loss) },
    { label: "停利 Take Profit", value: formatPrice(setup.take_profit) },
    { label: "成立時價格 reference_price", value: formatPrice(setup.reference_price) },
    { label: "風報比 RR", value: formatDecimal(setup.risk_reward) },
  ];
}

/** 成立當下的背景：是哪一個定義找到的、方向、大週期的方向、時段與市場狀態。 */
export function listContextFacts(setup: Setup): SetupFact[] {
  return [
    { label: "定義", value: `${setup.definition}（v${setup.definition_version}）` },
    { label: "模型", value: setup.setup_type },
    { label: "方向", value: describeDirection(setup.direction) },
    { label: "HTF Bias", value: setup.htf_bias ?? EMPTY_VALUE },
    { label: "時段 Sessions", value: listOrNone(setup.sessions) },
    { label: "趨勢 trend_regime", value: setup.trend_regime ?? EMPTY_VALUE },
    { label: "波動 volatility_regime", value: setup.volatility_regime ?? EMPTY_VALUE },
  ];
}

/** 決定 Setup 狀態的條件：沒通過的必要條件、碰到的排除條件、成立的加分條件。 */
export function listConditionFacts(setup: Setup): SetupFact[] {
  return [
    { label: "未通過的必要條件 failed_required", value: listOrNone(setup.failed_required) },
    { label: "碰到的排除條件 hit_exclusions", value: listOrNone(setup.hit_exclusions) },
    { label: "成立的加分條件 optional_met", value: listOrNone(setup.optional_met) },
  ];
}

/** 每一個條件在成立當下成立與否（必要、加分、排除三種角色都在裡面）。 */
export function listConditionStates(setup: Setup): SetupFact[] {
  return Object.entries(setup.conditions).map(([name, isMet]) => ({
    label: name,
    value: isMet ? "成立" : "不成立",
  }));
}

/** 成立當下的特徵，依名稱排序；當下還不知道的特徵（null）顯示破折號。 */
export function listFeatureFacts(sample: Sample): SetupFact[] {
  return Object.keys(sample.features)
    .sort()
    .map((name) => {
      const value = sample.features[name];
      return { label: name, value: value === null ? EMPTY_VALUE : formatDecimal(value) };
    });
}

function listTradeFacts(label: SetupLabel, formatPrice: PriceFormatter): SetupFact[] {
  return [
    ...optional("停利 is_win", label.is_win, (isWin) => (isWin ? "是" : "否")),
    ...optional("進場時間 entry_time", label.entry_time, formatUtcMinute),
    ...optional("出場時間 exit_time", label.exit_time, formatUtcMinute),
    ...optional("出場價 exit_price", label.exit_price, formatPrice),
    ...optional("R realized_r", label.realized_r, formatR),
    ...optional("R（扣除成本）realized_r_net", label.realized_r_net, formatR),
    ...optional("MFE", label.mfe_r, formatR),
    ...optional("MAE", label.mae_r, formatR),
    ...optional("等待進場 bars_to_entry", label.bars_to_entry, formatBars),
    ...optional("持有 bars_held", label.bars_held, formatBars),
  ];
}

function listLabelFacts(label: SetupLabel | null, formatPrice: PriceFormatter): SetupFact[] {
  if (label === null) {
    return [];
  }
  const notes = label.notes.length === 0 ? null : label.notes.join(NOTE_SEPARATOR);
  return [
    { label: "結果 outcome", value: describeOutcome(label.outcome) },
    ...listTradeFacts(label, formatPrice),
    ...optional("結果確定於 label_end_time", label.label_end_time, formatUtcMinute),
    { label: "判定依據 resolution", value: describeResolution(label.resolution) },
    ...optional("切分 split", label.split, describeSplit),
    ...optional("剔除原因 purge_reason", label.purge_reason, String),
    ...optional("樣本權重 sample_weight", label.sample_weight, formatDecimal),
    ...optional("補充說明 notes", notes, String),
  ];
}

/**
 * 成立之後才發生的事（事後資訊）：標籤，以及 Setup 的失效。
 * 這些在 Setup 成立的當下都還不知道，只能當作訓練目標或事後檢視。
 * 沒有標籤、也沒有失效過的 Setup 回傳空的清單。
 */
export function listHindsightFacts(setup: Setup, formatPrice: PriceFormatter): SetupFact[] {
  return [
    ...listLabelFacts(setup.label, formatPrice),
    ...optional("失效時間 invalidated_at", setup.invalidated_at, formatUtcMinute),
    ...optional("失效原因 invalidation_reason", setup.invalidation_reason, String),
  ];
}
