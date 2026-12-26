import { Card } from "@/components/Card";
import { DataTable, type DataTableColumn } from "@/components/DataTable";
import { JsonDetails } from "@/components/JsonDetails";
import { StatusBadge } from "@/components/StatusBadge";
import { formatCount, formatLatencyMs } from "@/lib/format";
import type { ToolCall } from "@/types/agents";

import { describeRole, presentToolStatus } from "./agentLabels";
import { figureCell, figureColumn, textCell } from "./cells";

const COLUMNS: readonly DataTableColumn<ToolCall>[] = [
  figureColumn("sequence", "順序", (call) => formatCount(call.sequence)),
  { id: "role", header: "角色", render: (call) => textCell(describeRole(call.role)) },
  { id: "tool", header: "工具", render: (call) => figureCell(call.tool) },
  {
    id: "status",
    header: "結果",
    render: (call) => <StatusBadge {...presentToolStatus(call.status)} />,
  },
  figureColumn("latency_ms", "耗時（毫秒）", (call) => formatLatencyMs(call.latency_ms)),
];

function renderCallContent(call: ToolCall) {
  return (
    <div className="flex flex-col gap-1">
      <JsonDetails title={`#${call.sequence} 查詢的參數`} value={call.arguments} />
      <JsonDetails title={`#${call.sequence} 回傳的內容`} value={call.result} />
    </div>
  );
}

/** 每一次工具呼叫：LLM 能看到的資料全部在這裡，可以逐筆檢查。 */
export function ToolCallsPanel({ calls }: { calls: readonly ToolCall[] }) {
  return (
    <Card
      aside={<span className="figure text-small text-muted">{formatCount(calls.length)} 次</span>}
      title="工具呼叫"
    >
      <p className="px-card pb-4 text-small text-muted">
        LLM 只能透過這些唯讀的工具看資料，而且只看得到 Setup 成立當下已經知道的內容。
      </p>
      <DataTable
        columns={COLUMNS}
        emptyMessage="沒有使用任何工具。"
        getRowKey={(call) => String(call.sequence)}
        label="工具呼叫"
        minWidthClass="min-w-160"
        renderDetail={renderCallContent}
        rows={calls}
        skeletonRowCount={0}
      />
    </Card>
  );
}
