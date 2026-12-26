"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { formatMoney, formatSignedMoney } from "@/features/backtesting/backtestFormat";
import { usePaperTransactions, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { EMPTY_VALUE, formatCount, formatDecimal } from "@/lib/format";
import type { PaperTransaction } from "@/types/paperTrading";

import { figureCell, figureColumn, labelCell, timeCell } from "./ledgerCells";
import { decimalOrEmpty } from "./paperFormat";
import { LEDGER_PAGE_SIZE, PagedLedgerCard } from "./PagedLedgerCard";
import { describeTransactionKind } from "./paperLabels";

const SKELETON_ROW_COUNT = 4;
const PERCENT = 100;

/** 資金費率原本是比例（0.0001），顯示成百分比；只有資金費率結算有。 */
function formatFundingRate(rate: number | null): string {
  return rate === null ? EMPTY_VALUE : `${formatDecimal(rate * PERCENT)}%`;
}

function describeLiquidity(isTaker: boolean | null): string {
  if (isTaker === null) {
    return EMPTY_VALUE;
  }
  return isTaker ? "吃單 Taker" : "掛單 Maker";
}

const TRANSACTION_COLUMNS: readonly DataTableColumn<PaperTransaction>[] = [
  figureColumn("sequence", "#", (transaction) => formatCount(transaction.sequence)),
  { id: "time", header: "時間", render: (transaction) => timeCell(transaction.time) },
  {
    id: "kind",
    header: "種類",
    render: (transaction) => labelCell(describeTransactionKind(transaction.kind)),
  },
  { id: "symbol", header: "標的", render: (transaction) => figureCell(transaction.symbol) },
  figureColumn("contracts", "口數", (transaction) => decimalOrEmpty(transaction.contracts)),
  figureColumn("price", "價格", (transaction) => decimalOrEmpty(transaction.price)),
  figureColumn("reference_price", "參考價", (transaction) =>
    decimalOrEmpty(transaction.reference_price),
  ),
  {
    id: "is_taker",
    header: "吃單 / 掛單",
    render: (transaction) => labelCell(describeLiquidity(transaction.is_taker)),
  },
  figureColumn("fee", "手續費", (transaction) => formatMoney(transaction.fee)),
  figureColumn("rate", "資金費率", (transaction) => formatFundingRate(transaction.rate)),
  figureColumn("amount", "餘額變動", (transaction) => formatSignedMoney(transaction.amount)),
  {
    id: "note",
    header: "備註",
    render: (transaction) => (
      <span className="break-words text-secondary">{transaction.note ?? EMPTY_VALUE}</span>
    ),
  },
];

type TransactionsPanelProps = {
  sessionId: string;
  pollInterval: PaperPollInterval;
};

/**
 * 交易明細（`GET /paper-trading/transactions`）：每一次模擬的成交與資金費率結算讓餘額改變了多少。
 * 成交價已經包含滑價與點差，參考價是沒有滑價時的價格。
 */
export function TransactionsPanel({ sessionId, pollInterval }: TransactionsPanelProps) {
  const [offset, setOffset] = useState(0);
  const query = usePaperTransactions(sessionId, { limit: LEDGER_PAGE_SIZE, offset }, pollInterval);

  return (
    <PagedLedgerCard
      errorTitle="無法取得交易明細"
      header={
        <p className="px-card pb-4 text-small text-muted">
          每一筆都是模擬的成交或資金費率結算。價格已經包含滑價與點差，參考價是沒有滑價時的價格；「餘額變動」是這一筆讓餘額增加多少（負數是減少）。
        </p>
      }
      offset={offset}
      onPageChange={setOffset}
      query={query}
      title="交易明細 Transactions"
    >
      {(transactions) => (
        <DataTable
          columns={TRANSACTION_COLUMNS}
          emptyMessage="這個帳戶還沒有任何成交或資金費率結算。"
          getRowKey={(transaction) => String(transaction.sequence)}
          label="交易明細"
          minWidthClass="min-w-300"
          rows={transactions}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
    </PagedLedgerCard>
  );
}
