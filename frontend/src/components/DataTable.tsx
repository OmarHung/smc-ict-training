"use client";

import type { ReactNode } from "react";

import { useHasMoreRight } from "@/hooks/useHasMoreRight";

import { Skeleton } from "./Skeleton";

export interface DataTableColumn<Row> {
  id: string;
  header: string;
  /** 數字欄靠右對齊，位數才會上下對齊。 */
  align?: "left" | "right";
  /** 表格比容器寬、要水平捲動時，這一欄固定在右邊不跟著捲走（放操作按鈕的最後一欄）。 */
  isPinned?: boolean;
  render: (row: Row) => ReactNode;
}

type DataTableProps<Row> = {
  /** 表格的名稱，給輔助科技用；畫面上的標題由外層的 Card 提供。 */
  label: string;
  columns: readonly DataTableColumn<Row>[];
  /** 還在載入時為 null：表頭照常顯示，資料列的位置放佔位色塊。 */
  rows: readonly Row[] | null;
  getRowKey: (row: Row) => string;
  /** 後端回傳空清單時的說明。 */
  emptyMessage: string;
  skeletonRowCount: number;
  /** 表格的最小寬度（例如 `min-w-160`）；容器比它窄時在卡片內水平捲動，不會撐破頁面。 */
  minWidthClass: string;
  /** 主列下方橫跨整列的補充內容（錯誤訊息、展開的明細）；回傳 null 就不顯示。 */
  renderDetail?: (row: Row) => ReactNode;
};

const HEADER_CELL = "h-9 font-normal whitespace-nowrap";
const BODY_CELL = "h-row py-2 align-middle";

/** 第一欄與最後一欄貼齊卡片的內距，中間的欄位只留右側間距。 */
function edgePadding(index: number, columnCount: number): string {
  const left = index === 0 ? "pl-card" : "";
  const right = index === columnCount - 1 ? "pr-card" : "pr-4";
  return `${left} ${right}`;
}

function alignment(align: DataTableColumn<unknown>["align"]): string {
  return align === "right" ? "text-right" : "text-left";
}

/**
 * 固定在右邊的欄位：底色與卡片相同，蓋住捲到它下面的欄位；左邊留間距，內容不會貼在一起。
 * 底下還有欄位時左緣漸淡，看得出內容是延伸到後面，而不是被切掉。
 */
const PINNED_CELL =
  "sticky right-0 bg-surface pl-4 before:pointer-events-none before:absolute before:inset-y-0 before:right-full before:hidden before:w-8 before:bg-linear-to-l before:from-surface before:to-transparent group-data-more/table:before:block";

function pinning(isPinned: DataTableColumn<unknown>["isPinned"]): string {
  return isPinned === true ? PINNED_CELL : "";
}

type SkeletonRowsProps<Row> = {
  rowCount: number;
  columns: readonly DataTableColumn<Row>[];
};

/** 載入中的佔位列。固定的欄位與表頭一樣固定，資料回來時版面不會跳動。 */
function SkeletonRows<Row>({ rowCount, columns }: SkeletonRowsProps<Row>) {
  return Array.from({ length: rowCount }, (_, rowIndex) => (
    <tr aria-hidden="true" className="border-t border-rule" key={rowIndex}>
      {columns.map((column, columnIndex) => (
        <td
          className={`${BODY_CELL} ${edgePadding(columnIndex, columns.length)} ${pinning(column.isPinned)}`}
          key={column.id}
        >
          <Skeleton className="h-3 w-3/4" />
        </td>
      ))}
    </tr>
  ));
}

function HeaderRow<Row>({ columns }: { columns: readonly DataTableColumn<Row>[] }) {
  return (
    <tr className="text-small text-muted">
      {columns.map((column, index) => (
        <th
          className={`${HEADER_CELL} ${alignment(column.align)} ${edgePadding(index, columns.length)} ${pinning(column.isPinned)}`}
          key={column.id}
          scope="col"
        >
          {column.header}
        </th>
      ))}
    </tr>
  );
}

type DataRowProps<Row> = {
  row: Row;
  columns: readonly DataTableColumn<Row>[];
  renderDetail?: (row: Row) => ReactNode;
};

/** 一筆資料：主列，以及有補充內容時緊接在下方、橫跨整列的那一列。 */
function DataRow<Row>({ row, columns, renderDetail }: DataRowProps<Row>) {
  const detail = renderDetail?.(row) ?? null;

  return (
    <>
      <tr className="border-t border-rule">
        {columns.map((column, index) => (
          <td
            className={`${BODY_CELL} ${alignment(column.align)} ${edgePadding(index, columns.length)} ${pinning(column.isPinned)}`}
            key={column.id}
          >
            {column.render(row)}
          </td>
        ))}
      </tr>
      {detail !== null && (
        <tr>
          <td className="px-card pb-3" colSpan={columns.length}>
            {/* 補充內容可能是另一個更寬的表格；不讓它把主表格撐寬，由它自己捲動。 */}
            <div className="contain-inline-size">{detail}</div>
          </td>
        </tr>
      )}
    </>
  );
}

/**
 * 資料表格：欄位由設定決定，載入中、沒有資料與有資料三種情況共用同一個版面。
 * 資料列完全來自 `rows`，載入中只顯示佔位色塊，不會出現任何數值。
 */
export function DataTable<Row>({
  label,
  columns,
  rows,
  getRowKey,
  emptyMessage,
  skeletonRowCount,
  minWidthClass,
  renderDetail,
}: DataTableProps<Row>) {
  const { ref, hasMore } = useHasMoreRight();
  if (rows !== null && rows.length === 0) {
    return <p className="px-card pb-card text-muted">{emptyMessage}</p>;
  }

  return (
    <>
      {/* 可以水平捲動的區域要能用鍵盤聚焦，才捲得到右邊的欄位。 */}
      <div
        aria-label={label}
        className="group/table overflow-x-auto pb-2"
        data-more={hasMore ? "" : undefined}
        ref={ref}
        role="group"
        tabIndex={0}
      >
        <table className={`w-full border-collapse ${minWidthClass}`}>
          <thead>
            <HeaderRow columns={columns} />
          </thead>
          <tbody>
            {rows === null ? (
              <SkeletonRows columns={columns} rowCount={skeletonRowCount} />
            ) : (
              rows.map((row) => (
                <DataRow
                  columns={columns}
                  key={getRowKey(row)}
                  renderDetail={renderDetail}
                  row={row}
                />
              ))
            )}
          </tbody>
        </table>
      </div>
      {hasMore && (
        <p aria-hidden="true" className="px-card pb-3 text-right text-small text-muted">
          往右捲動還有更多欄位 →
        </p>
      )}
    </>
  );
}
