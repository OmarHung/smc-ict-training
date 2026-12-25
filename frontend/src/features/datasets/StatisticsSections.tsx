import type { ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { DetailSection } from "@/components/DetailList";
import { FactList, type Fact } from "@/components/FactList";
import { EMPTY_VALUE, formatCount, formatDecimal, formatFixed, formatUtcMinute } from "@/lib/format";
import { describeResolution } from "@/lib/setupLabels";
import type { DatasetStatisticsContent } from "@/types/dataset";

import {
  formatShare,
  listCounts,
  listMissingFeatures,
  listSplitRows,
  type SplitRow,
} from "./datasetStatistics";
import { renderCount, renderFigure } from "./OutcomeTable";

type Statistics = DatasetStatisticsContent;

const WEIGHT_FRACTION_DIGITS = 3;
const LIST_SEPARATOR = "、";
const INLINE_LIST = "flex flex-col gap-1 text-small text-secondary";

type TableSectionProps = {
  title: string;
  children: ReactNode;
};

/** 內容是表格的一段：標題對齊卡片的內距，表格自己貼齊卡片的邊。 */
export function TableSection({ title, children }: TableSectionProps) {
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <h3 className="px-card text-small font-medium text-ink">{title}</h3>
      {children}
    </div>
  );
}

const SPLIT_COLUMNS: readonly DataTableColumn<SplitRow>[] = [
  {
    id: "role",
    header: "切分",
    render: (row) => <span className="whitespace-nowrap text-ink">{row.label}</span>,
  },
  { id: "samples", header: "樣本", align: "right", render: (row) => renderCount(row.segment.samples) },
  { id: "traded", header: "成交", align: "right", render: (row) => renderCount(row.segment.traded) },
  {
    id: "win_rate",
    header: "停利比例",
    align: "right",
    render: (row) => renderFigure(formatShare(row.segment.win_rate)),
  },
  { id: "start", header: "開始", render: (row) => renderFigure(formatUtcMinute(row.segment.start)) },
  { id: "end", header: "結束", render: (row) => renderFigure(formatUtcMinute(row.segment.end)) },
];

function listSplitFacts(splits: Statistics["splits"]): Fact[] {
  return [
    { label: "剔除 Purged", value: `${formatCount(splits.purged)} 筆` },
    { label: "未分配 Unassigned", value: `${formatCount(splits.unassigned)} 筆` },
    { label: "相鄰兩段的間隔 embargo_hours", value: `${formatDecimal(splits.embargo_hours)} 小時` },
  ];
}

/** 訓練、驗證、測試依時間先後切開：每一段的筆數與涵蓋的期間。沒辦法切分時說明原因。 */
export function SplitsSection({ splits }: { splits: Statistics["splits"] }) {
  return (
    <TableSection title="切分 Splits">
      {splits.available ? (
        <DataTable
          columns={SPLIT_COLUMNS}
          emptyMessage="這個版本沒有任何一段切分。"
          getRowKey={(row) => row.role}
          label="切分"
          minWidthClass="min-w-160"
          rows={listSplitRows(splits)}
          skeletonRowCount={0}
        />
      ) : (
        <p className="px-card text-warning">{splits.problem ?? "這個版本沒有切分。"}</p>
      )}
      <div className="px-card">
        <FactList facts={listSplitFacts(splits)} />
      </div>
    </TableSection>
  );
}

function listClassBalanceFacts(balance: Statistics["class_balance"]): Fact[] {
  const weights = balance.class_weights;
  const weightText =
    weights === null
      ? EMPTY_VALUE
      : `win ${formatFixed(weights.win, WEIGHT_FRACTION_DIGITS)} · other ${formatFixed(weights.other, WEIGHT_FRACTION_DIGITS)}`;

  return [
    { label: "停利 wins", value: formatCount(balance.wins) },
    { label: "其他 others", value: formatCount(balance.others) },
    { label: "停利占比 win_share", value: formatShare(balance.win_share) },
    { label: "類別權重 class_weights", value: weightText },
  ];
}

/** 類別平衡：停利與其他結果各有幾筆，以及讓兩類一樣重要所需的權重。 */
export function ClassBalanceSection({ balance }: { balance: Statistics["class_balance"] }) {
  return (
    <DetailSection className="px-card" title="類別平衡 Class Balance">
      <FactList facts={listClassBalanceFacts(balance)} />
    </DetailSection>
  );
}

/** 有缺值的特徵與缺值的比例。 */
function MissingFeatures({ features }: { features: Statistics["features"] }) {
  const missing = listMissingFeatures(features);
  if (missing.length === 0) {
    return <p className="text-small text-muted">沒有任何特徵有缺值。</p>;
  }
  return (
    <ul aria-label="有缺值的特徵" className={INLINE_LIST}>
      {missing.map(({ name, ratio }) => (
        <li key={name}>
          <span className="figure">{name}</span>{" "}
          <span className="figure text-warning">{formatShare(ratio)}</span>
        </li>
      ))}
    </ul>
  );
}

/** 只有部分定義才有的特徵：其他定義的樣本在這些特徵上會是缺值。 */
function DefinitionSpecificFeatures({ features }: { features: Statistics["features"] }) {
  const entries = Object.entries(features.definition_specific);
  if (entries.length === 0) {
    return <p className="text-small text-muted">所有特徵每個定義都有。</p>;
  }
  return (
    <ul aria-label="只有部分定義才有的特徵" className={INLINE_LIST}>
      {entries.map(([name, definitions]) => (
        <li className="figure break-words" key={name}>
          {name}：{definitions.join(LIST_SEPARATOR)}
        </li>
      ))}
    </ul>
  );
}

/** 特徵：總數、有缺值的，以及只有部分定義才有的。 */
export function FeaturesSection({ features }: { features: Statistics["features"] }) {
  return (
    <DetailSection className="px-card" title="特徵 Features">
      <FactList facts={[{ label: "特徵數", value: formatCount(features.count) }]} />
      <MissingFeatures features={features} />
      <DefinitionSpecificFeatures features={features} />
    </DetailSection>
  );
}

/** 標籤的結果是依據什麼判定的：每一種方式各有幾筆。 */
export function ResolutionSection({ labels }: { labels: Statistics["labels"] }) {
  const counts = listCounts(labels.resolution, describeResolution);

  return (
    <DetailSection className="px-card" title="標籤判定方式 Resolution">
      <ul aria-label="標籤判定方式" className={INLINE_LIST}>
        {counts.map(({ key, label, count }) => (
          <li key={key}>
            {label} <span className="figure text-ink">{formatCount(count)}</span>
          </li>
        ))}
      </ul>
      <FactList
        facts={[{ label: "有補充說明的標籤 with_notes", value: formatCount(labels.with_notes) }]}
      />
    </DetailSection>
  );
}
