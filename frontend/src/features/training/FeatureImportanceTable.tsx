"use client";

import { useState } from "react";

import { Button } from "@/components/Button";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { formatCount } from "@/lib/format";
import type { FeatureImportance } from "@/types/training";

import { renderFigure } from "./metricCells";
import { formatMetric, formatProbability, formatSignedMetric } from "./trainingFormat";

/** 預設只列出最重要的幾個特徵，其餘的收在「顯示全部」後面。 */
export const VISIBLE_FEATURE_LIMIT = 10;

/** 橫條的尺寸（px）。長度是相對於同一張表裡最大的那個平均絕對貢獻。 */
const BAR_WIDTH = 96;
const BAR_HEIGHT = 6;
const BAR_RADIUS = 2;

/** 表格裡最大的平均絕對貢獻；沒有任何有效的值時是 0（不畫橫條）。 */
function findLargest(features: readonly FeatureImportance[]): number {
  return features.reduce((largest, feature) => Math.max(largest, feature.mean_abs ?? 0), 0);
}

type MagnitudeProps = {
  value: number | null;
  largest: number;
};

/** 平均絕對貢獻：數字加上一條橫條。橫條只是輔助，數字才是內容，所以不給輔助科技讀。 */
function Magnitude({ value, largest }: MagnitudeProps) {
  const ratio = value === null || largest <= 0 ? 0 : Math.min(1, Math.max(0, value / largest));

  return (
    <span className="inline-flex items-center justify-end gap-3">
      <svg
        aria-hidden="true"
        className="flex-none"
        height={BAR_HEIGHT}
        viewBox={`0 0 ${BAR_WIDTH} ${BAR_HEIGHT}`}
        width={BAR_WIDTH}
      >
        <rect className="fill-raised" height={BAR_HEIGHT} rx={BAR_RADIUS} width={BAR_WIDTH} />
        {ratio > 0 && (
          <rect
            className="fill-secondary"
            height={BAR_HEIGHT}
            rx={BAR_RADIUS}
            width={BAR_WIDTH * ratio}
          />
        )}
      </svg>
      {renderFigure(formatMetric(value))}
    </span>
  );
}

function buildColumns(largest: number): DataTableColumn<FeatureImportance>[] {
  return [
    {
      id: "feature",
      header: "特徵",
      render: (row) => <span className="figure whitespace-nowrap text-ink">{row.feature}</span>,
    },
    {
      id: "mean_abs",
      header: "平均絕對貢獻",
      align: "right",
      render: (row) => <Magnitude largest={largest} value={row.mean_abs} />,
    },
    {
      id: "share",
      header: "佔全部貢獻的比例",
      align: "right",
      render: (row) => renderFigure(formatProbability(row.share)),
    },
    {
      id: "mean",
      header: "平均貢獻",
      align: "right",
      render: (row) => renderFigure(formatSignedMetric(row.mean)),
    },
    {
      id: "direction",
      header: "特徵值與貢獻的等級相關",
      align: "right",
      render: (row) => renderFigure(formatSignedMetric(row.direction)),
    },
    {
      id: "missing_share",
      header: "缺值比例",
      align: "right",
      render: (row) => renderFigure(formatProbability(row.missing_share)),
    },
  ];
}

type FeatureImportanceTableProps = {
  /** 表格的名稱，給輔助科技用。 */
  label: string;
  features: readonly FeatureImportance[];
};

/**
 * 模型的輸出依據哪些特徵（SHAP）：依平均絕對貢獻由大到小，順序照後端回傳的。
 * 特徵很多時先列出最前面的幾個，其餘的按一下才展開。
 */
export function FeatureImportanceTable({ label, features }: FeatureImportanceTableProps) {
  const [isShowingAll, setIsShowingAll] = useState(false);
  const visible = isShowingAll ? features : features.slice(0, VISIBLE_FEATURE_LIMIT);

  return (
    <div className="flex min-w-0 flex-col">
      <DataTable
        columns={buildColumns(findLargest(features))}
        emptyMessage="後端沒有回報任何特徵的貢獻。"
        getRowKey={(row) => row.feature}
        label={label}
        minWidthClass="min-w-200"
        rows={visible}
        skeletonRowCount={0}
      />
      {features.length > VISIBLE_FEATURE_LIMIT && (
        <div className="border-t border-rule px-card py-3">
          <Button onClick={() => setIsShowingAll((current) => !current)} variant="text">
            {isShowingAll
              ? `只顯示前 ${formatCount(VISIBLE_FEATURE_LIMIT)} 個特徵`
              : `顯示全部 ${formatCount(features.length)} 個特徵`}
          </Button>
        </div>
      )}
    </div>
  );
}
