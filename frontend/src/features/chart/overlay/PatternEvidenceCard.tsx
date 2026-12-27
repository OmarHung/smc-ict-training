import Link from "next/link";

import { Card } from "@/components/Card";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { StatusBadge } from "@/components/StatusBadge";
import { formatPointRange, formatPoints } from "@/features/research/researchLabels";

import {
  breakEvenRate,
  describeCost,
  describeCount,
  EVIDENCE_PERIOD,
  formatR,
  formatRate,
  formatRRange,
  listEvidence,
  PATTERN_LABELS,
  presentLevel,
  type EvidenceRow,
  type EvidenceScope,
} from "./patternEvidence";

function TwoLines({ main, note }: { main: string; note: string }) {
  return (
    <span className="flex flex-col whitespace-nowrap">
      <span className="figure text-ink">{main}</span>
      <span className="figure text-small text-muted">{note}</span>
    </span>
  );
}

const COLUMNS: readonly DataTableColumn<EvidenceRow>[] = [
  { id: "pattern", header: "型態", render: (row) => PATTERN_LABELS[row.pattern] },
  { id: "level", header: "證據", render: (row) => <StatusBadge {...presentLevel(row)} /> },
  {
    id: "hit",
    header: "成立率",
    align: "right",
    render: (row) => <span className="figure">{formatRate(row.hitRate)}</span>,
  },
  {
    id: "random",
    header: "隨機",
    align: "right",
    render: (row) => <span className="figure">{formatRate(row.randomRate)}</span>,
  },
  {
    id: "difference",
    header: "比隨機（百分點）",
    align: "right",
    render: (row) => <TwoLines main={formatPoints(row.difference)} note={formatPointRange(row)} />,
  },
  {
    id: "cost",
    header: "扣成本平均",
    align: "right",
    render: (row) => <TwoLines main={formatR(row.netR)} note={formatRRange(row)} />,
  },
  { id: "result", header: "扣成本後", render: (row) => describeCost(row) },
  {
    id: "count",
    header: "次數",
    align: "right",
    render: (row) => <span className="figure whitespace-nowrap">{describeCount(row)}</span>,
  },
];

function Explanation({ timeframe }: { timeframe: string }) {
  return (
    <div className="flex flex-col gap-1 px-card pb-4 text-secondary">
      <p>
        ★ 只代表比隨便挑一個時間進場好，不代表會賺；打平大約需要 {formatRate(breakEvenRate(timeframe))}。
      </p>
      <p className="text-small text-muted">
        成立：48 根內先往預期方向走 1 ATR 加成本，而且之前沒有反向走 1 ATR。
        BTC、ETH 合計，{EVIDENCE_PERIOD}，不會自動更新；不是單次的機率。
      </p>
    </div>
  );
}

/** 這個時間框架每一種型態過去多常成立，包含圖上沒有畫的 Displacement、Sweep 與 PO3。 */
export function PatternEvidenceCard({ symbol, timeframe }: EvidenceScope) {
  const rows = listEvidence({ symbol, timeframe });
  return (
    <Card title={`型態證據 ${timeframe}`}>
      {rows.length === 0 ? (
        <p className="px-card pb-card text-muted">
          {symbol} {timeframe} 沒有檢驗數字；只檢驗過 BTC、ETH 永續合約的 1H 與 4H。
        </p>
      ) : (
        <>
          <Explanation timeframe={timeframe} />
          <DataTable
            columns={COLUMNS}
            emptyMessage="沒有檢驗數字"
            getRowKey={(row) => row.pattern}
            label="型態證據"
            minWidthClass="min-w-240"
            rows={rows}
            skeletonRowCount={0}
          />
          <p className="border-t border-rule px-card py-4 text-small text-muted">
            Order Block 與 CHoCH 是用較嚴格的 protected 規則檢驗的，數字僅供參考。
            <Link
              className="mx-1 text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
              href="/monitoring"
            >
              監控頁
            </Link>
            的「型態準度」只看最近兩年，而且不含成本，所以數字不同。
          </p>
        </>
      )}
    </Card>
  );
}
