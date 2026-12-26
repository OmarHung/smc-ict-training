import type { ReactNode } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { formatCount } from "@/lib/format";
import { keepWording, type Reword } from "@/lib/wording";
import type { BacktestMetrics } from "@/types/backtest";

import { describeDecision, describeOrderOutcome } from "./backtestLabels";
import { PerformanceFactList } from "./PerformanceFactList";
import { listActivityFacts } from "./performanceFacts";
import { listCountRows, type CountRow } from "./performanceRows";

/** 「結果 → 次數」的表格欄位；第一欄的名稱依表格而不同。 */
function buildCountColumns(header: string): DataTableColumn<CountRow>[] {
  return [
    { id: "label", header, render: (row) => <span className="text-secondary">{row.label}</span> },
    {
      id: "count",
      header: "次數",
      align: "right",
      render: (row) => <span className="figure whitespace-nowrap text-ink">{formatCount(row.count)}</span>,
    },
  ];
}

const DECISION_COLUMNS = buildCountColumns("決策結果");
const ORDER_COLUMNS = buildCountColumns("進場單的結果");

type CountTableProps = {
  title: string;
  note: string;
  /** 表格的名稱，給輔助科技用。 */
  label: string;
  columns: readonly DataTableColumn<CountRow>[];
  rows: readonly CountRow[];
  emptyMessage: string;
};

/** 一張「結果 → 次數」的表格，由多到少。報告沒有這一段時說沒有資料。 */
function CountTable({ title, note, label, columns, rows, emptyMessage }: CountTableProps) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <h4 className="px-card text-small font-medium text-ink">{title}</h4>
      <p className="px-card text-small text-muted">{note}</p>
      <DataTable
        columns={columns}
        emptyMessage={emptyMessage}
        getRowKey={(row) => row.key}
        label={label}
        minWidthClass="min-w-80"
        rows={rows}
        skeletonRowCount={0}
      />
    </div>
  );
}

function SectionHeading({ children }: { children: ReactNode }) {
  return <h3 className="px-card text-small font-medium text-ink">{children}</h3>;
}

type ActivitySectionProps = {
  metrics: BacktestMetrics;
  /** 說明文字的用語（模擬交易把「回測」換成「模擬交易」）；沒有給時原樣顯示。 */
  reword?: Reword;
  /** 進場單的結果怎麼稱呼；沒有給時用回測的名稱。 */
  describeOrder?: (code: string) => string;
};

/**
 * 訊號、決策與進場單：有多少 Setup 送進決策引擎、決策引擎怎麼處理它們、下出去的進場單最後怎麼了，
 * 以及回測過程中的資金費率結算、強制平倉與停止交易的時間。
 */
export function ActivitySection({
  metrics,
  reword = keepWording,
  describeOrder = describeOrderOutcome,
}: ActivitySectionProps) {
  const facts = listActivityFacts(metrics).map((fact) => ({ ...fact, label: reword(fact.label) }));

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <SectionHeading>訊號、決策與進場單 Signals, Decisions & Orders</SectionHeading>
      <div className="px-card">
        <PerformanceFactList facts={facts} label={reword("訊號與回測過程")} />
      </div>
      <div className="grid grid-cols-1 gap-x-gutter gap-y-4 xl:grid-cols-2">
        <CountTable
          columns={DECISION_COLUMNS}
          emptyMessage="績效報告沒有決策結果的統計（沒有資料）。"
          label="決策結果"
          note="每一個送進決策引擎的 Setup 最後的決定：買進、賣出、等待（風險限制）或拒絕（哪一項檢查沒過）。"
          rows={listCountRows(metrics.decisions, describeDecision)}
          title="決策結果 Decisions"
        />
        <CountTable
          columns={ORDER_COLUMNS}
          emptyMessage="績效報告沒有進場單結果的統計（沒有資料）。"
          label="進場單的結果"
          note="決定下單之後，進場單最後有沒有成交。"
          rows={listCountRows(metrics.orders, (code) => reword(describeOrder(code)))}
          title="進場單的結果 Orders"
        />
      </div>
    </div>
  );
}
