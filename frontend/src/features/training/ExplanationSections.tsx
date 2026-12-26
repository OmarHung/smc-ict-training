"use client";

import { useState } from "react";

import { ChoiceField } from "@/components/ChoiceField";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import type { Explanation, LossExplanation } from "@/types/training";

import { FeatureImportanceTable } from "./FeatureImportanceTable";
import { NoData, renderFigure } from "./metricCells";
import { formatOptionalCount, formatSignedMetric } from "./trainingFormat";
import { describeClass, describeTarget } from "./trainingLabels";

type DefinitionExplanations = NonNullable<Explanation["by_definition"]>;
type LossFeature = NonNullable<LossExplanation["features"]>[number];

const SECTION = "flex min-w-0 flex-col gap-3";
const SECTION_TITLE = "px-card text-small font-medium text-ink";
const SECTION_NOTE = "px-card text-small text-muted";

/** 依 Setup 定義分開看：模型在那個定義的樣本上依據哪些特徵。 */
export function DefinitionSection({ byDefinition }: { byDefinition: DefinitionExplanations | null }) {
  const definitions = Object.keys(byDefinition ?? {}).sort();
  const [selected, setSelected] = useState<string | null>(null);
  // 還沒有選的時候看第一個定義。
  const current = selected !== null && definitions.includes(selected) ? selected : definitions[0];
  const entry = byDefinition === null || current === undefined ? null : byDefinition[current];

  return (
    <div className={SECTION}>
      <h3 className={SECTION_TITLE}>依 Setup 定義 By Definition</h3>
      {entry === null || current === undefined ? (
        <NoData>模型解釋沒有依 Setup 定義分開的結果（沒有資料）。</NoData>
      ) : (
        <>
          <div className="px-card">
            <ChoiceField
              legend="Setup 定義"
              name="explanation-definition"
              onChange={setSelected}
              options={definitions.map((definition) => ({ value: definition, label: definition }))}
              selected={[current]}
              type="radio"
            />
          </div>
          <p className={SECTION_NOTE}>
            <span className="figure">{current}</span> 在被解釋的樣本裡有{" "}
            <span className="figure text-secondary">{formatOptionalCount(entry.row_count)}</span>{" "}
            筆；樣本少的定義，這裡的數字不確定性很大。
          </p>
          {entry.features === null ? (
            <NoData>這個定義沒有特徵的貢獻（沒有資料）。</NoData>
          ) : (
            <FeatureImportanceTable
              features={entry.features}
              key={current}
              label={`${current} 的特徵貢獻`}
            />
          )}
        </>
      )}
    </div>
  );
}

const LOSS_COLUMNS: readonly DataTableColumn<LossFeature>[] = [
  {
    id: "feature",
    header: "特徵",
    render: (row) => <span className="figure whitespace-nowrap text-ink">{row.feature}</span>,
  },
  {
    id: "mean",
    header: "平均貢獻",
    align: "right",
    render: (row) => renderFigure(formatSignedMetric(row.mean)),
  },
];

/** 標題與說明照後端的說法：分類是「偏向停損」，Expected R 是「偏向虧損」。 */
function describeLoss(loss: LossExplanation): { title: string; note: string } {
  const count = formatOptionalCount(loss.row_count);
  if (loss.class !== null) {
    const label = describeClass(loss.class);
    return {
      title: `偏向${label}`,
      note: `模型在實際${label}的 ${count} 筆樣本上，平均把這個類別的分數往上推最多的特徵。這是模型的依據，不是虧損的原因。`,
    };
  }
  const target = loss.target === null ? "目標" : describeTarget(loss.target);
  return {
    title: "偏向虧損",
    note: `模型在實際虧損的 ${count} 筆樣本上，平均把預測（${target}）往下拉最多的特徵。這是模型的依據，不是虧損的原因。`,
  };
}

/** 模型在實際停損（分類）或實際虧損（Expected R）的樣本上依據的特徵。 */
export function LossSection({ loss }: { loss: LossExplanation | null }) {
  if (loss === null) {
    return (
      <div className={SECTION}>
        <h3 className={SECTION_TITLE}>偏向停損 / 虧損</h3>
        <NoData>模型解釋沒有這一段（沒有資料）。</NoData>
      </div>
    );
  }
  const { title, note } = describeLoss(loss);

  return (
    <div className={SECTION}>
      <h3 className={SECTION_TITLE}>{title}</h3>
      <p className={SECTION_NOTE}>{note}</p>
      {loss.features === null ? (
        <NoData>這一段沒有特徵的貢獻（沒有資料）。</NoData>
      ) : (
        <DataTable
          columns={LOSS_COLUMNS}
          emptyMessage="後端沒有回報任何特徵的貢獻。"
          getRowKey={(row) => row.feature}
          label={title}
          minWidthClass="min-w-80"
          rows={loss.features}
          skeletonRowCount={0}
        />
      )}
    </div>
  );
}
