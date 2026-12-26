import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";
import { StatusBadge } from "@/components/StatusBadge";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import type { Headline, Model, TrainingOptions } from "@/types/training";

import { describeBaselineVerdict, describeModel, isTestSetSmall } from "./training";
import { formatInterval, formatMetric } from "./trainingFormat";
import {
  describeAlgorithm,
  describeLossMetric,
  describeRanking,
  describeTask,
} from "./trainingLabels";

const UNKNOWN = <span className="text-muted">{EMPTY_VALUE}</span>;

/** 欄位底下那一行小字：這個數字是哪一種指標。 */
function Caption({ children }: { children: ReactNode }) {
  return <span className="block text-small whitespace-nowrap text-muted">{children}</span>;
}

/** 測試集上的數字；模型沒有 `headline`（報告缺少測試集）時整欄顯示破折號。 */
function headlineColumn(
  id: string,
  header: string,
  render: (headline: Headline, model: Model) => ReactNode,
): DataTableColumn<Model> {
  return {
    id,
    header,
    align: "right",
    render: (model) => (model.headline === null ? UNKNOWN : render(model.headline, model)),
  };
}

function figure(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

/** 測試集的樣本數；少於啟用門檻時用琥珀色標出來，並寫明門檻。 */
function renderSamples(headline: Headline, options: TrainingOptions | null): ReactNode {
  if (!isTestSetSmall(headline.samples, options)) {
    return figure(formatCount(headline.samples));
  }
  return (
    <>
      <span className="figure whitespace-nowrap text-warning">{formatCount(headline.samples)}</span>
      <span className="block text-small whitespace-nowrap text-warning">樣本太少</span>
    </>
  );
}

/** 這是哪一個模型、用哪一個資料集版本訓練的。 */
const IDENTITY_COLUMNS: readonly DataTableColumn<Model>[] = [
  {
    id: "name",
    header: "模型",
    render: (model) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{describeModel(model)}</span>
        <Caption>
          {describeTask(model.task)} · {describeAlgorithm(model.algorithm)}
        </Caption>
      </>
    ),
  },
  {
    id: "dataset",
    header: "資料集",
    render: (model) => (
      <span className="figure whitespace-nowrap text-secondary">{describeModel(model.dataset)}</span>
    ),
  },
];

/** 測試集上的數字。 */
function buildHeadlineColumns(options: TrainingOptions | null): DataTableColumn<Model>[] {
  return [
    headlineColumn("samples", "測試集樣本數", (headline) => renderSamples(headline, options)),
    headlineColumn("model_loss", "模型的損失", (headline) => (
      <>
        {figure(formatMetric(headline.model))}
        <Caption>{describeLossMetric(headline.metric)}</Caption>
      </>
    )),
    headlineColumn("baseline_loss", "基準的損失", (headline) =>
      figure(formatMetric(headline.baseline)),
    ),
    headlineColumn("improvement", "改善（95% 區間）", (headline) =>
      figure(formatInterval(headline.improvement)),
    ),
    headlineColumn("calibration_error", "ECE", (headline) =>
      figure(formatMetric(headline.calibration_error)),
    ),
    headlineColumn("ranking", "排序能力", (headline, model) => (
      <>
        {figure(formatMetric(headline.ranking))}
        <Caption>{describeRanking(model.task)}</Caption>
      </>
    )),
  ];
}

/** 結論：有沒有比基準好、登錄當下有沒有通過啟用檢查、現在是不是使用中。 */
const STATUS_COLUMNS: readonly DataTableColumn<Model>[] = [
  {
    id: "verdict",
    header: "與基準比較",
    render: (model) => <StatusBadge {...describeBaselineVerdict(model)} />,
  },
  {
    id: "gates",
    // 啟用時後端會再檢查一次（多了訓練流程與套件版本），所以這裡標明是登錄當下的結果
    header: "啟用檢查（登錄當下）",
    render: (model) =>
      model.gates_passed ? (
        <StatusBadge label="通過" tone="positive" />
      ) : (
        <StatusBadge label="未通過" tone="negative" />
      ),
  },
  {
    id: "active",
    header: "使用中",
    render: (model) =>
      model.is_active ? (
        <StatusBadge label="使用中" tone="neutral" />
      ) : (
        <span className="whitespace-nowrap text-muted">未使用</span>
      ),
  },
];

/**
 * 模型清單的欄位（明細那一欄以外）。結論排在數字前面：表格比畫面寬時，
 * 不用往右捲就看得到「有沒有比基準好、能不能啟用」。數字全部來自測試集；
 * 「與基準比較」照後端的判定直接寫出結論，沒有比基準好的模型不用綠色。
 *
 * @param options 訓練的設定，用來判斷測試集是否少於啟用門檻；還沒有取得時不標示
 */
export function buildModelColumns(options: TrainingOptions | null): DataTableColumn<Model>[] {
  return [...IDENTITY_COLUMNS, ...STATUS_COLUMNS, ...buildHeadlineColumns(options)];
}
