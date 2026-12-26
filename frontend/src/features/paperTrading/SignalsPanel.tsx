"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { ErrorState } from "@/components/ErrorState";
import { SelectField } from "@/components/SelectField";
import { formatScore } from "@/features/backtesting/backtestFormat";
import { usePaperSignal, usePaperSignals, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { toggleMember } from "@/lib/collections";
import { formatDecimal } from "@/lib/format";
import { toResourceView } from "@/lib/resourceView";
import { describeDirection } from "@/lib/setupLabels";
import type { PaperSignal } from "@/types/paperTrading";

import { ExpandButton, figureColumn, labelCell, timeCell } from "./ledgerCells";
import { LEDGER_PAGE_SIZE, PagedLedgerCard } from "./PagedLedgerCard";
import { describeSignalAction, describeSignalDecision, SIGNAL_ACTIONS } from "./paperLabels";
import { SignalEvidence } from "./SignalEvidence";

const SKELETON_ROW_COUNT = 5;

const ACTION_OPTIONS = SIGNAL_ACTIONS.map((action) => ({
  value: action,
  label: describeSignalAction(action),
}));

function signalDetailId(signal: Pick<PaperSignal, "setup_id">): string {
  return `paper-signal-${signal.setup_id}`;
}

const SIGNAL_COLUMNS: readonly DataTableColumn<PaperSignal>[] = [
  { id: "detected_at", header: "成立時間", render: (signal) => timeCell(signal.detected_at) },
  {
    id: "symbol",
    header: "標的",
    render: (signal) => (
      <>
        <span className="figure whitespace-nowrap text-ink">{signal.symbol}</span>
        <span className="figure block text-small text-muted">{signal.timeframe}</span>
      </>
    ),
  },
  {
    id: "definition",
    header: "定義",
    render: (signal) => (
      <span className="figure whitespace-nowrap text-secondary">{signal.definition}</span>
    ),
  },
  { id: "direction", header: "方向", render: (signal) => labelCell(describeDirection(signal.direction)) },
  {
    id: "decision",
    header: "決定與原因",
    render: (signal) => <span className="text-ink">{describeSignalDecision(signal)}</span>,
  },
  figureColumn("entry_price", "進場價", (signal) => formatDecimal(signal.entry_price)),
  figureColumn("stop_loss", "停損", (signal) => formatDecimal(signal.stop_loss)),
  figureColumn("take_profit", "停利", (signal) => formatDecimal(signal.take_profit)),
  figureColumn("score", "模型分數", (signal) => formatScore(signal.score)),
  figureColumn("threshold", "門檻", (signal) => formatScore(signal.threshold)),
];

type SignalDetailProps = {
  id: string;
  sessionId: string;
  setupId: string;
};

/** 一個訊號展開之後的內容：另外向後端取得每一項檢查、Setup 的依據與特徵。 */
function SignalDetail({ id, sessionId, setupId }: SignalDetailProps) {
  const query = usePaperSignal(sessionId, setupId);
  const view = toResourceView(query, "keep");

  return (
    <div className="flex flex-col gap-4 rounded-chip bg-ground p-4" id={id}>
      {view.kind === "loading" && (
        <p className="text-muted" role="status">
          正在讀取這個訊號的檢查與 Setup…
        </p>
      )}
      {view.kind === "error" && (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title="無法取得這個訊號的檢查與 Setup"
        />
      )}
      {view.kind === "ready" && <SignalEvidence signal={view.data} />}
    </div>
  );
}

/** 篩選條件、目前的頁數與展開的列。換篩選條件時回到第一頁，展開的列也收起來。 */
function useSignalTable() {
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());

  const changeAction = (next: string) => {
    setAction(next);
    setOffset(0);
    setExpanded(new Set());
  };
  const toggleRow = (setupId: string) => setExpanded((current) => toggleMember(current, setupId));

  return { action, offset, expanded, changeAction, setOffset, toggleRow };
}

/** 最後一欄：展開 / 收合這個訊號的明細。 */
function buildDetailColumn(
  expanded: ReadonlySet<string>,
  onToggle: (setupId: string) => void,
): DataTableColumn<PaperSignal> {
  return {
    id: "detail",
    header: "明細",
    align: "right",
    isPinned: true,
    render: (signal) => (
      <ExpandButton
        controls={signalDetailId(signal)}
        isExpanded={expanded.has(signal.setup_id)}
        label={`訊號 ${signal.setup_id}`}
        onToggle={() => onToggle(signal.setup_id)}
      />
    ),
  };
}

type SignalFilterProps = {
  /** 只看哪一種決定；空字串是全部。 */
  action: string;
  onChange: (action: string) => void;
};

/** 表格上方：這張表列的是什麼，以及只看某一種決定的篩選。 */
function SignalFilter({ action, onChange }: SignalFilterProps) {
  return (
    <div className="flex flex-col gap-3 px-card pb-4">
      <p className="text-small text-muted">
        每一個 Setup 的決定都列在這裡，沒有進場的也在；「等待」是帳戶狀態（風險限制）不允許，「拒絕」是某一項檢查沒過。
      </p>
      <div className="max-w-60">
        <SelectField
          emptyLabel="全部"
          label="決定"
          onChange={onChange}
          options={ACTION_OPTIONS}
          value={action}
        />
      </div>
    </div>
  );
}

type SignalsPanelProps = {
  sessionId: string;
  pollInterval: PaperPollInterval;
};

/**
 * 訊號（`GET /paper-trading/signals`）：每一個送進決策引擎的 Setup，包含沒有進場的，以及沒有進場的原因。
 * 可以只看某一種決定；展開一列可以看決策與風險限制的每一項檢查。
 */
export function SignalsPanel({ sessionId, pollInterval }: SignalsPanelProps) {
  const table = useSignalTable();
  const filter = table.action === "" ? {} : { action: table.action };
  const query = usePaperSignals(
    sessionId,
    { ...filter, limit: LEDGER_PAGE_SIZE, offset: table.offset },
    pollInterval,
  );

  return (
    <PagedLedgerCard
      errorTitle="無法取得訊號"
      header={<SignalFilter action={table.action} onChange={table.changeAction} />}
      offset={table.offset}
      onPageChange={table.setOffset}
      query={query}
      title="訊號 Signals"
    >
      {(signals) => (
        <DataTable
          columns={[...SIGNAL_COLUMNS, buildDetailColumn(table.expanded, table.toggleRow)]}
          emptyMessage={
            table.action === "" ? "這個帳戶還沒有任何訊號。" : "沒有符合篩選條件的訊號。"
          }
          getRowKey={(signal) => signal.setup_id}
          label="訊號"
          minWidthClass="min-w-300"
          renderDetail={(signal) =>
            table.expanded.has(signal.setup_id) ? (
              <SignalDetail
                id={signalDetailId(signal)}
                sessionId={sessionId}
                setupId={signal.setup_id}
              />
            ) : null
          }
          rows={signals}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
    </PagedLedgerCard>
  );
}
