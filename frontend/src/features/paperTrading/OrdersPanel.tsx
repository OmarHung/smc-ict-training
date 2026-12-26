"use client";

import { useState } from "react";

import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { formatMoney } from "@/features/backtesting/backtestFormat";
import { usePaperOrders, type PaperPollInterval } from "@/hooks/usePaperTrading";
import { formatDecimal } from "@/lib/format";
import { describeDirection } from "@/lib/setupLabels";
import type { PaperOrder } from "@/types/paperTrading";

import { figureCell, figureColumn, labelCell, timeCell } from "./ledgerCells";
import { LEDGER_PAGE_SIZE, PagedLedgerCard } from "./PagedLedgerCard";
import { describeOrderType, describePaperOrderStatus } from "./paperLabels";

const SKELETON_ROW_COUNT = 3;

const ORDER_COLUMNS: readonly DataTableColumn<PaperOrder>[] = [
  { id: "submitted_at", header: "送出時間", render: (order) => timeCell(order.submitted_at) },
  { id: "symbol", header: "標的", render: (order) => figureCell(order.symbol) },
  { id: "direction", header: "方向", render: (order) => labelCell(describeDirection(order.direction)) },
  { id: "order_type", header: "種類", render: (order) => labelCell(describeOrderType(order.order_type)) },
  figureColumn("price", "價格", (order) => formatDecimal(order.price)),
  figureColumn("stop_loss", "停損", (order) => formatDecimal(order.stop_loss)),
  figureColumn("take_profit", "停利", (order) => formatDecimal(order.take_profit)),
  figureColumn("contracts", "口數", (order) => formatDecimal(order.contracts)),
  figureColumn("risk_amount", "風險金額", (order) => formatMoney(order.risk_amount)),
  { id: "deadline", header: "期限", render: (order) => timeCell(order.deadline) },
  { id: "status", header: "狀態", render: (order) => labelCell(describePaperOrderStatus(order.status)) },
  { id: "closed_at", header: "結束時間", render: (order) => timeCell(order.closed_at) },
];

type OrdersPanelProps = {
  sessionId: string;
  pollInterval: PaperPollInterval;
};

/**
 * 進場單（`GET /paper-trading/orders`）：每一張單送出的時間、價格、期限與最後的狀態。
 * 這些是模擬的委託，沒有送到任何交易所。
 */
export function OrdersPanel({ sessionId, pollInterval }: OrdersPanelProps) {
  const [offset, setOffset] = useState(0);
  const query = usePaperOrders(sessionId, { limit: LEDGER_PAGE_SIZE, offset }, pollInterval);

  return (
    <PagedLedgerCard
      errorTitle="無法取得進場單"
      header={
        <p className="px-card pb-4 text-small text-muted">
          模擬的進場單，沒有送到任何交易所；到期限還沒成交就取消。
        </p>
      }
      offset={offset}
      onPageChange={setOffset}
      query={query}
      title="進場單 Orders"
    >
      {(orders) => (
        <DataTable
          columns={ORDER_COLUMNS}
          emptyMessage="這個帳戶還沒有任何進場單。"
          getRowKey={(order) => `${order.setup_id}-${order.submitted_at}`}
          label="進場單"
          minWidthClass="min-w-300"
          rows={orders}
          skeletonRowCount={SKELETON_ROW_COUNT}
        />
      )}
    </PagedLedgerCard>
  );
}
