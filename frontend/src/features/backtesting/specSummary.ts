import type { Fact } from "@/components/FactList";
import {
  EMPTY_VALUE,
  formatCount,
  formatDecimal,
  formatUtcDateTime,
  formatUtcMinute,
} from "@/lib/format";
import { BACKTEST_JOB_STATUS_PRESENTATION } from "@/lib/status";
import { compareTimeframes } from "@/lib/timeframes";
import type {
  BacktestDetail,
  BacktestResultSummary,
  BacktestSourceData,
  BacktestSpec,
} from "@/types/backtest";

import { formatMoney } from "./backtestFormat";
import {
  describeBacktestStage,
  describeEntryOrder,
  describeFillRule,
  describeSizingMethod,
} from "./backtestLabels";

/**
 * 回測明細上方那張卡片的內容：工作本身、儲存的設定、實際讀了哪些市場資料。
 * 這裡只把後端的值整理成文字；設定或資料來源裡沒有的值一律是破折號，不補任何預設值。
 */

/** 風險限制是 null 代表使用者關掉了這一項，和「不知道」（破折號）是兩回事。 */
const NO_LIMIT = "不限制";
const LIST_SEPARATOR = "、";
const VERSION_SEPARATOR = " · ";

type Formatter<Value> = (value: Value) => string;

/** 有值才格式化；沒有值是破折號。 */
function optional<Value>(value: Value | null, format: Formatter<Value>): string {
  return value === null ? EMPTY_VALUE : format(value);
}

/** 設定裡某一段的一個欄位；整段都沒有時是 null。 */
function read<Section extends object, Key extends keyof Section>(
  section: Section | null,
  key: Key,
): Section[Key] | null {
  return section === null ? null : section[key];
}

const asText: Formatter<string> = (value) => value;
const asPercent: Formatter<number> = (value) => `${formatDecimal(value)}%`;
const asMultiple: Formatter<number> = (value) => `${formatDecimal(value)} 倍`;
const asDays: Formatter<number> = (value) => `${formatCount(value)} 天`;
const asHours: Formatter<number> = (value) => `${formatDecimal(value)} 小時`;
const asBars: Formatter<number> = (value) => `${formatCount(value)} 根`;
const asPositions: Formatter<number> = (value) => `${formatCount(value)} 個`;
const asTrades: Formatter<number> = (value) => `${formatCount(value)} 筆`;
const asFunding: Formatter<boolean> = (value) => (value ? "計入" : "不計入");

/** 狀態與目前的階段。階段只有執行中與失敗的回測才有（失敗的停在出錯的那一步）。 */
export function describeJobStatus(job: Pick<BacktestDetail, "status" | "stage">): string {
  const status = BACKTEST_JOB_STATUS_PRESENTATION[job.status].label;
  return job.stage === null ? status : `${status}（階段：${describeBacktestStage(job.stage)}）`;
}

/** 工作本身：狀態、時間、範圍、標的，以及用來確認是不是同一份設定的指紋與版本。 */
export function listJobFacts(job: BacktestDetail): Fact[] {
  return [
    { label: "狀態與階段", value: describeJobStatus(job) },
    {
      label: "回測範圍",
      value: `${formatUtcMinute(job.range_start)} → ${formatUtcMinute(job.range_end)}`,
    },
    { label: "交易所", value: job.exchange },
    { label: "標的", value: job.symbols.join(LIST_SEPARATOR) },
    { label: "建立時間", value: formatUtcDateTime(job.created_at) },
    { label: "開始時間", value: optional(job.started_at, formatUtcDateTime) },
    { label: "完成時間", value: optional(job.finished_at, formatUtcDateTime) },
    { label: "嘗試次數", value: formatCount(job.attempts) },
    { label: "建立者", value: job.requested_by },
    { label: "設定指紋 spec_fingerprint", value: job.spec_fingerprint },
    { label: "回測版本 backtest_version", value: job.backtest_version },
    { label: "回測編號", value: job.id },
  ];
}

type SpecDefinition = NonNullable<BacktestSpec["definitions"]>[number];

/** 一份 Setup 定義：名稱，後面標出它所在的時間框架。 */
function describeDefinition(definition: SpecDefinition): string {
  const name = optional(definition.name, asText);
  return definition.timeframe === null ? name : `${name}（${definition.timeframe}）`;
}

/** 這次回測用了哪些 Setup 定義；設定裡沒有記錄時是破折號。 */
export function describeDefinitions(spec: BacktestSpec): string {
  const definitions = spec.definitions ?? [];
  return definitions.length === 0
    ? EMPTY_VALUE
    : definitions.map(describeDefinition).join(LIST_SEPARATOR);
}

/** 撮合與交易成本：用哪個時間框架撮合、怎麼進場、手續費、滑價與點差。 */
export function listExecutionFacts(spec: BacktestSpec): Fact[] {
  const { execution } = spec;
  return [
    { label: "Setup 定義 definitions", value: describeDefinitions(spec) },
    { label: "撮合時間框架 timeframe", value: optional(read(execution, "timeframe"), asText) },
    {
      label: "進場方式 entry_order",
      value: optional(read(execution, "entry_order"), describeEntryOrder),
    },
    { label: "成交規則 fill_rule", value: optional(read(execution, "fill_rule"), describeFillRule) },
    {
      label: "Maker 手續費 maker_fee_pct",
      value: optional(read(execution, "maker_fee_pct"), asPercent),
    },
    {
      label: "Taker 手續費 taker_fee_pct",
      value: optional(read(execution, "taker_fee_pct"), asPercent),
    },
    { label: "滑價 slippage_pct", value: optional(read(execution, "slippage_pct"), asPercent) },
    { label: "點差 spread_pct", value: optional(read(execution, "spread_pct"), asPercent) },
    {
      label: "最長持有 K 線數 max_holding_bars",
      value: optional(read(execution, "max_holding_bars"), asBars),
    },
    { label: "資金費率 apply_funding", value: optional(read(execution, "apply_funding"), asFunding) },
  ];
}

/** 帳戶：起始資金、槓桿，以及每一筆交易的部位大小怎麼算。 */
export function listAccountFacts(spec: BacktestSpec): Fact[] {
  const { account } = spec;
  const sizing = read(account, "sizing");
  return [
    { label: "起始資金 initial_equity", value: optional(read(account, "initial_equity"), formatMoney) },
    { label: "槓桿 leverage", value: optional(read(account, "leverage"), asMultiple) },
    {
      label: "部位大小的算法 sizing.method",
      value: optional(read(sizing, "method"), describeSizingMethod),
    },
    { label: "每筆風險占權益 sizing.risk_pct", value: optional(read(sizing, "risk_pct"), asPercent) },
    {
      label: "每筆風險的金額 sizing.risk_amount",
      value: optional(read(sizing, "risk_amount"), formatMoney),
    },
  ];
}

/**
 * 帳戶層級的風險限制。可以關掉的限制在設定裡是 null，顯示「不限制」；
 * 整段設定都沒有記錄時才是破折號。
 */
export function listRiskFacts(spec: BacktestSpec): Fact[] {
  const { risk } = spec;
  const limit = (value: number | null, format: Formatter<number>): string => {
    if (risk === null) {
      return EMPTY_VALUE;
    }
    return value === null ? NO_LIMIT : format(value);
  };
  return [
    { label: "槓桿上限 max_leverage", value: optional(read(risk, "max_leverage"), asMultiple) },
    {
      label: "每日虧損上限 max_daily_loss_pct",
      value: limit(read(risk, "max_daily_loss_pct"), asPercent),
    },
    {
      label: "最大回撤上限 max_drawdown_pct",
      value: limit(read(risk, "max_drawdown_pct"), asPercent),
    },
    {
      label: "同時持有的部位上限 max_open_positions",
      value: limit(read(risk, "max_open_positions"), asPositions),
    },
    {
      label: "總曝險上限 max_total_exposure_pct",
      value: limit(read(risk, "max_total_exposure_pct"), asPercent),
    },
    {
      label: "連續虧損上限 max_consecutive_losses",
      value: limit(read(risk, "max_consecutive_losses"), asTrades),
    },
    {
      label: "連續虧損後的冷卻 consecutive_loss_cooldown_hours",
      value: optional(read(risk, "consecutive_loss_cooldown_hours"), asHours),
    },
    {
      label: "相關商品同方向的風險上限 max_correlated_risk_pct",
      value: limit(read(risk, "max_correlated_risk_pct"), asPercent),
    },
  ];
}

function describeVersions(versions: Readonly<Record<string, string>>): string {
  const entries = Object.entries(versions);
  return entries.length === 0
    ? EMPTY_VALUE
    : entries.map(([name, version]) => `${name} ${version}`).join(VERSION_SEPARATOR);
}

/** 暖機天數，以及建立回測當時各模組的版本。 */
export function listVersionFacts(spec: BacktestSpec): Fact[] {
  return [
    { label: "暖機天數 warmup_days", value: optional(spec.warmup_days, asDays) },
    { label: "各模組的版本 versions", value: optional(spec.versions, describeVersions) },
  ];
}

type AiFilterSpec = NonNullable<BacktestSpec["ai_filters"]>[number];
type StrategyName = Pick<BacktestResultSummary, "model_id" | "label">;

/** 一個 AI 過濾：回測完成之後用策略的名稱（含模型名稱與門檻），否則只有模型編號與門檻。 */
function describeAiFilter(filter: AiFilterSpec, results: readonly StrategyName[]): string {
  if (filter.model_id === null) {
    return EMPTY_VALUE;
  }
  const strategy = results.find((result) => result.model_id === filter.model_id);
  if (strategy !== undefined) {
    return `${strategy.label} · 模型編號 ${filter.model_id}`;
  }
  return `模型編號 ${filter.model_id}（分數 ≥ ${optional(filter.threshold, formatDecimal)}）`;
}

/** 設定裡的每一個 AI 過濾；沒有設定 AI 過濾時是空的。 */
export function listAiFilterFacts(spec: BacktestSpec, results: readonly StrategyName[]): Fact[] {
  return (spec.ai_filters ?? []).map((filter, index) => ({
    label: `AI 過濾 ${index + 1}`,
    value: describeAiFilter(filter, results),
  }));
}

/** 資料來源的摘要：讀了哪一段時間、暖機從什麼時候開始，以及整批資料的檢查碼。 */
export function listSourceFacts(
  source: BacktestSourceData,
  sourceDataVersion: string | null,
): Fact[] {
  return [
    {
      label: "資料範圍",
      value: `${optional(source.start, formatUtcMinute)} → ${optional(source.end, formatUtcMinute)}`,
    },
    { label: "暖機起點 warmup_start", value: optional(source.warmup_start, formatUtcMinute) },
    {
      label: "撮合時間框架 execution_timeframe",
      value: optional(source.execution_timeframe, asText),
    },
    { label: "資料檢查碼 source_data_version", value: optional(sourceDataVersion, asText) },
  ];
}

/** 一個標的在一個時間框架上讀到的 K 線。 */
export interface SourceSeriesRow {
  /** 列的識別：標的加時間框架。 */
  key: string;
  symbol: string;
  timeframe: string;
  bars: number | null;
  missingBars: number | null;
  firstBarTime: string | null;
  lastBarTime: string | null;
}

/** 每個標的、每個時間框架各一列；同一個標的裡時間框架由短到長。 */
export function listSourceSeries(source: BacktestSourceData): SourceSeriesRow[] {
  return Object.entries(source.symbols ?? {}).flatMap(([symbol, data]) =>
    Object.entries(data.series ?? {})
      .sort(([a], [b]) => compareTimeframes(a, b))
      .map(([timeframe, series]) => ({
        key: `${symbol}:${timeframe}`,
        symbol,
        timeframe,
        bars: series.bars,
        missingBars: series.missing_bars,
        firstBarTime: series.first_bar_time,
        lastBarTime: series.last_bar_time,
      })),
  );
}

/** 一個標的讀到的資金費率。 */
export interface FundingRow {
  symbol: string;
  count: number | null;
  firstTime: string | null;
  lastTime: string | null;
}

/** 每個標的的資金費率：有幾筆、從什麼時候到什麼時候。來源沒有記錄的值是 null。 */
export function listFundingRows(source: BacktestSourceData): FundingRow[] {
  return Object.entries(source.symbols ?? {}).map(([symbol, data]) => ({
    symbol,
    count: read(data.funding_rates, "count"),
    firstTime: read(data.funding_rates, "first_time"),
    lastTime: read(data.funding_rates, "last_time"),
  }));
}
