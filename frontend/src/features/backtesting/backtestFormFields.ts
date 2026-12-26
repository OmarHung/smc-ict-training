import { formatDecimal } from "@/lib/format";
import { parseDecimalInput } from "@/lib/formInput";

/**
 * 建立回測表單的數值欄位：每個欄位對應設定裡的哪個參數、允許的範圍，以及留白代表什麼。
 * 範圍以後端為準（backend/app/modules/backtesting/config.py 的 ExecutionConfig / AccountConfig、
 * backend/app/modules/risk_management/limits.py 的 RiskLimits、sizing.py 的 SizingConfig）。
 * 預設值不寫在這裡：一律來自 `GET /api/v1/backtests/options` 的 `defaults`。
 */

/** config.py 的 `MAX_COST_PCT`：手續費、滑價、點差的上限（%）。 */
export const MAX_COST_PCT = 5;
/** config.py 的 `MAX_INITIAL_EQUITY`。 */
const MAX_INITIAL_EQUITY = 1e12;
/** config.py 的 `MAX_LEVERAGE`。 */
const MAX_LEVERAGE = 125;
/** limits.py 的 `MAX_PCT` 與 sizing.py 的 `MAX_RISK_PCT`。 */
const MAX_PCT = 100;
/** limits.py 的 `MAX_EXPOSURE_PCT`。 */
const MAX_EXPOSURE_PCT = 100_000;
/** limits.py 的 `MAX_COUNT`。 */
const MAX_COUNT = 10_000;

/** 交易成本的四個欄位（`execution`）。 */
export type CostField = "makerFeePct" | "takerFeePct" | "slippagePct" | "spreadPct";
/** 帳戶的三個欄位（`account`）。 */
export type AccountField = "initialEquity" | "leverage" | "riskPct";
/** 進階設定裡的風險限制（`risk`）。 */
export type RiskLimitField =
  | "maxLeverage"
  | "maxDailyLossPct"
  | "maxDrawdownPct"
  | "maxOpenPositions"
  | "maxTotalExposurePct"
  | "maxConsecutiveLosses";

export type NumberField = CostField | AccountField | RiskLimitField;

/** 一個數值欄位的規則。 */
export interface NumberFieldSpec<Field extends NumberField = NumberField> {
  field: Field;
  label: string;
  /** 這個參數的作用。 */
  description: string;
  min: number;
  /** 下限本身算不算合規；false 代表一定要大於下限。 */
  isMinAllowed: boolean;
  /** 上限（含）；null 代表後端沒有設上限。 */
  max: number | null;
  isInteger: boolean;
  /** 可以留白：留白代表不限制，送出 null。 */
  isOptional: boolean;
  /** 為什麼有這條規則；寫在錯誤訊息的最後。 */
  reason?: string;
}

export const COST_FIELDS: readonly NumberFieldSpec<CostField>[] = [
  {
    field: "makerFeePct",
    label: "掛單手續費 % maker_fee_pct",
    description: "掛單成交的手續費，占成交金額的百分比；可以是 0。",
    min: 0,
    isMinAllowed: true,
    max: MAX_COST_PCT,
    isInteger: false,
    isOptional: false,
  },
  {
    field: "takerFeePct",
    label: "吃單手續費 % taker_fee_pct",
    description: "吃單成交的手續費，占成交金額的百分比；必須大於 0。",
    min: 0,
    isMinAllowed: false,
    max: MAX_COST_PCT,
    isInteger: false,
    isOptional: false,
    reason: "回測必須包含手續費",
  },
  {
    field: "slippagePct",
    label: "滑價 % slippage_pct",
    description: "吃單成交時，成交價比觸發價差多少百分比（一律往不利的方向）。",
    min: 0,
    isMinAllowed: true,
    max: MAX_COST_PCT,
    isInteger: false,
    isOptional: false,
  },
  {
    field: "spreadPct",
    label: "點差 % spread_pct",
    description: "買賣價差占價格的百分比；吃單成交再多付一半。",
    min: 0,
    isMinAllowed: true,
    max: MAX_COST_PCT,
    isInteger: false,
    isOptional: false,
  },
];

export const ACCOUNT_FIELDS: readonly NumberFieldSpec<AccountField>[] = [
  {
    field: "initialEquity",
    label: "起始資金 initial_equity",
    description: "回測開始時的帳戶權益（報價幣）。",
    min: 0,
    isMinAllowed: false,
    max: MAX_INITIAL_EQUITY,
    isInteger: false,
    isOptional: false,
  },
  {
    field: "leverage",
    label: "槓桿 leverage",
    description: "下單使用的槓桿倍數；不可以超過進階設定裡的最大槓桿。",
    min: 0,
    isMinAllowed: false,
    max: MAX_LEVERAGE,
    isInteger: false,
    isOptional: false,
  },
  {
    field: "riskPct",
    label: "每筆風險 % risk_pct",
    description: "每一筆交易的風險占當下權益（含未實現損益）的百分比。",
    min: 0,
    isMinAllowed: false,
    max: MAX_PCT,
    isInteger: false,
    isOptional: false,
  },
];

export const RISK_LIMIT_FIELDS: readonly NumberFieldSpec<RiskLimitField>[] = [
  {
    field: "maxLeverage",
    label: "最大槓桿 max_leverage",
    description: "單筆槓桿的上限，實際還會再受交易所對該商品的上限限制；這一項不能停用。",
    min: 0,
    isMinAllowed: false,
    max: null,
    isInteger: false,
    isOptional: false,
  },
  {
    field: "maxDailyLossPct",
    label: "單日最大虧損 % max_daily_loss_pct",
    description: "權益比當天（UTC）開始時少了這麼多 %（含未實現損益），當天不再開新倉。",
    min: 0,
    isMinAllowed: false,
    max: MAX_PCT,
    isInteger: false,
    isOptional: true,
  },
  {
    field: "maxDrawdownPct",
    label: "最大回撤 % max_drawdown_pct",
    description: "權益從最高點回落這麼多 % 就停止開新倉，而且不會自動恢復。",
    min: 0,
    isMinAllowed: false,
    max: MAX_PCT,
    isInteger: false,
    isOptional: true,
  },
  {
    field: "maxOpenPositions",
    label: "最多同時持有部位數 max_open_positions",
    description: "同時最多幾個部位；還沒成交的進場單也算。",
    min: 1,
    isMinAllowed: true,
    max: MAX_COUNT,
    isInteger: true,
    isOptional: true,
  },
  {
    field: "maxTotalExposurePct",
    label: "總曝險上限 % max_total_exposure_pct",
    description: "所有部位與掛單的名目價值合計，最多是權益的幾 %。",
    min: 0,
    isMinAllowed: false,
    max: MAX_EXPOSURE_PCT,
    isInteger: false,
    isOptional: true,
  },
  {
    field: "maxConsecutiveLosses",
    label: "最多連續虧損筆數 max_consecutive_losses",
    description: "連續虧損達到這麼多筆，就暫停開新倉一段冷卻期。",
    min: 1,
    isMinAllowed: true,
    max: MAX_COUNT,
    isInteger: true,
    isOptional: true,
  },
];

/** 表單上所有的數值欄位。 */
export const NUMBER_FIELDS: readonly NumberFieldSpec[] = [
  ...COST_FIELDS,
  ...ACCOUNT_FIELDS,
  ...RISK_LIMIT_FIELDS,
];

/** 欄位名稱 → 它的規則。 */
export const NUMBER_FIELD_SPECS = Object.fromEntries(
  NUMBER_FIELDS.map((spec) => [spec.field, spec]),
) as Record<NumberField, NumberFieldSpec>;

const BLANK_MEANS_UNLIMITED = "留白表示不限制";

function isWithinRange(value: number, spec: NumberFieldSpec): boolean {
  const isAboveMin = spec.isMinAllowed ? value >= spec.min : value > spec.min;
  return isAboveMin && (spec.max === null || value <= spec.max);
}

/** 欄位的值：留白是 null，不合規則（不是數值、超出範圍、不可留白卻留白）是 undefined。 */
export function parseNumberField(text: string, spec: NumberFieldSpec): number | null | undefined {
  if (text.trim() === "") {
    return spec.isOptional ? null : undefined;
  }
  const value = parseDecimalInput(text);
  if (value === null || (spec.isInteger && !Number.isInteger(value))) {
    return undefined;
  }
  return isWithinRange(value, spec) ? value : undefined;
}

/** 允許的範圍，例如「大於 0、不超過 5 的數值」。 */
export function describeFieldRange(spec: NumberFieldSpec): string {
  const kind = spec.isInteger ? "整數" : "數值";
  const min = formatDecimal(spec.min);
  if (spec.max === null) {
    return `大於 ${min} 的${kind}`;
  }
  const max = formatDecimal(spec.max);
  return spec.isMinAllowed
    ? `介於 ${min} 到 ${max} 之間的${kind}`
    : `大於 ${min}、不超過 ${max} 的${kind}`;
}

/** 欄位下方的說明：這個參數的作用、可以填的範圍，以及留白代表什麼。 */
export function describeNumberField(spec: NumberFieldSpec): string {
  const blank = spec.isOptional ? `；${BLANK_MEANS_UNLIMITED}` : "";
  return `${spec.description}可填${describeFieldRange(spec)}${blank}。`;
}

/** 這個欄位沒通過檢查時的訊息；通過時是 undefined。 */
export function validateNumberField(text: string, spec: NumberFieldSpec): string | undefined {
  if (parseNumberField(text, spec) !== undefined) {
    return undefined;
  }
  const blank = spec.isOptional ? `，或${BLANK_MEANS_UNLIMITED}` : "";
  const reason = spec.reason === undefined ? "" : `：${spec.reason}`;
  return `請輸入${describeFieldRange(spec)}${blank}${reason}。`;
}
