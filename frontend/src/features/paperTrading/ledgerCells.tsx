import type { ReactNode } from "react";

import type { DataTableColumn } from "@/components/DataTable";

import { momentOrEmpty } from "./paperFormat";

/** 模擬交易各個表格共用的儲存格樣式：數字與時間用等寬字，沒有值的地方是破折號。 */

export function figureCell(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

export function labelCell(text: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{text}</span>;
}

/** 時間（精確到分鐘，UTC）；沒有的時候是破折號。 */
export function timeCell(value: string | null): ReactNode {
  return <span className="figure whitespace-nowrap text-secondary">{momentOrEmpty(value)}</span>;
}

/** 靠右對齊的數字欄。 */
export function figureColumn<Row>(
  id: string,
  header: string,
  format: (row: Row) => string,
): DataTableColumn<Row> {
  return { id, header, align: "right", render: (row) => figureCell(format(row)) };
}

/** 展開 / 收合一列明細的按鈕。 */
export function ExpandButton({
  isExpanded,
  controls,
  label,
  onToggle,
}: {
  isExpanded: boolean;
  /** 展開之後那個區塊的 id。 */
  controls: string;
  /** 這一列是什麼，給輔助科技分辨各列的按鈕。 */
  label: string;
  onToggle: () => void;
}) {
  return (
    <button
      aria-controls={isExpanded ? controls : undefined}
      aria-expanded={isExpanded}
      aria-label={`${isExpanded ? "收合" : "展開"} ${label}`}
      className="cursor-pointer whitespace-nowrap text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
      onClick={onToggle}
      type="button"
    >
      {isExpanded ? "收合" : "展開"}
    </button>
  );
}
