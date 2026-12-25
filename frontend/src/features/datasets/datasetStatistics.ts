import { EMPTY_VALUE, formatFixed } from "@/lib/format";
import { formatR } from "@/lib/setupFacts";
import { describeDirection, describeSplit } from "@/lib/setupLabels";
import type { DatasetStatisticsContent, OutcomeSummary, SplitSegment } from "@/types/dataset";

/**
 * 把後端的統計整理成畫面上一列一列的資料。
 * 這些數字是標籤的出現頻率，不是策略績效：每個 Setup 獨立計算，沒有部位管理，也不是回測。
 */

const PERCENT = 100;
const SHARE_FRACTION_DIGITS = 1;

/** 代碼對應的名稱；沒有指定時直接顯示代碼本身。 */
type DescribeCode = (code: string) => string;

const asIs: DescribeCode = (code) => code;

/** 比例（0 到 1）顯示成百分比，固定一位小數；分母是 0（null）時顯示破折號。 */
export function formatShare(value: number | null): string {
  return value === null ? EMPTY_VALUE : `${formatFixed(value * PERCENT, SHARE_FRACTION_DIGITS)}%`;
}

/** 平均 R；沒有成交的樣本（null）時顯示破折號。 */
export function formatAverageR(value: number | null): string {
  return value === null ? EMPTY_VALUE : formatR(value);
}

/** 分組表的一列：一個分組的結果分布。 */
export interface OutcomeRow {
  key: string;
  label: string;
  summary: OutcomeSummary;
}

/** 一個分組方式底下的每一組，順序照後端回傳的。 */
export function listOutcomeRows(
  breakdown: Readonly<Record<string, OutcomeSummary>>,
  describeKey: DescribeCode = asIs,
): OutcomeRow[] {
  return Object.entries(breakdown).map(([key, summary]) => ({
    key,
    label: describeKey(key),
    summary,
  }));
}

/** 結果分布表的一列：哪一種分組方式底下的哪一組。 */
export interface OutcomeGroupRow extends OutcomeRow {
  /** 分組方式的名稱，例如「定義」。 */
  group: string;
}

const OVERALL_GROUP = "整體";
const OVERALL_LABEL = "全部";

/**
 * 結果分布表的所有列：先是整個資料集，接著依定義、方向、時段與市場狀態（趨勢、波動）分組。
 * 依標的與時間框架的分組後端也有提供，畫面目前沒有列出。
 */
export function listOutcomeGroups(samples: DatasetStatisticsContent["samples"]): OutcomeGroupRow[] {
  const groups: readonly [string, OutcomeRow[]][] = [
    ["定義", listOutcomeRows(samples.by_definition)],
    ["方向", listOutcomeRows(samples.by_direction, describeDirection)],
    ["時段", listOutcomeRows(samples.by_session)],
    ["趨勢", listOutcomeRows(samples.by_trend)],
    ["波動", listOutcomeRows(samples.by_volatility)],
  ];
  const overall = { key: OVERALL_GROUP, group: OVERALL_GROUP, label: OVERALL_LABEL, summary: samples.overall };

  return [
    overall,
    ...groups.flatMap(([group, rows]) =>
      rows.map((row) => ({ ...row, key: `${group}:${row.key}`, group })),
    ),
  ];
}

/** 切分的其中一段。 */
export interface SplitRow {
  role: string;
  label: string;
  segment: SplitSegment;
}

const SPLIT_ORDER = ["train", "validation", "test"] as const;

/** 依時間先後列出訓練、驗證、測試三段；資料集沒有的那一段不列出。 */
export function listSplitRows(splits: DatasetStatisticsContent["splits"]): SplitRow[] {
  return SPLIT_ORDER.flatMap((role) => {
    const segment = splits[role];
    return segment === null ? [] : [{ role, label: describeSplit(role), segment }];
  });
}

/** 一個代碼出現的次數。 */
export interface CodeCount {
  key: string;
  label: string;
  count: number;
}

/** 代碼 → 次數，次數多的排前面（一樣多時依代碼排序，順序才固定）。 */
export function listCounts(
  counts: Readonly<Record<string, number>>,
  describeKey: DescribeCode = asIs,
): CodeCount[] {
  return Object.entries(counts)
    .map(([key, count]) => ({ key, label: describeKey(key), count }))
    .sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));
}

/** 有缺值的特徵與它缺值的比例。 */
export interface MissingFeature {
  name: string;
  ratio: number;
}

/** 有缺值的特徵，缺得多的排前面。 */
export function listMissingFeatures(
  features: Pick<DatasetStatisticsContent["features"], "missing_ratio">,
): MissingFeature[] {
  return Object.entries(features.missing_ratio)
    .map(([name, ratio]) => ({ name, ratio }))
    .sort((a, b) => b.ratio - a.ratio || a.name.localeCompare(b.name));
}
