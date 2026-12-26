import type { ReactNode } from "react";
import Link from "next/link";

import type { DataTableColumn } from "@/components/DataTable";
import { LINK_CLASSES } from "@/components/linkClasses";
import { formatUtcMinute } from "@/lib/format";

/** LLM 各個清單共用的儲存格。 */

type NameCellProps = {
  href: string;
  name: string;
  /** 名稱下方的一行補充，例如用了哪個模型。 */
  note: string;
};

export function NameCell({ href, name, note }: NameCellProps) {
  return (
    <>
      <Link className={`figure ${LINK_CLASSES}`} href={href}>
        {name}
      </Link>
      <span className="block text-small whitespace-nowrap text-muted">{note}</span>
    </>
  );
}

export function figureCell(text: string): ReactNode {
  return <span className="figure whitespace-nowrap text-ink">{text}</span>;
}

export function textCell(text: string): ReactNode {
  return <span className="whitespace-nowrap text-secondary">{text}</span>;
}

/** 靠右對齊的數字欄。 */
export function figureColumn<Row>(
  id: string,
  header: string,
  format: (row: Row) => string,
): DataTableColumn<Row> {
  return { id, header, align: "right", render: (row) => figureCell(format(row)) };
}

export function timeColumn<Row>(
  id: string,
  header: string,
  read: (row: Row) => string,
): DataTableColumn<Row> {
  return {
    id,
    header,
    render: (row) => (
      <span className="figure whitespace-nowrap text-secondary">{formatUtcMinute(read(row))}</span>
    ),
  };
}

/** 主列下方：後端回報的失敗原因；沒有就不佔一列。 */
export function renderFailure(record: { error_message: string | null }): ReactNode {
  return record.error_message === null ? null : <FailureNote message={record.error_message} />;
}

export function FailureNote({ message }: { message: string }) {
  return (
    <p className="rounded-chip bg-negative-bg px-3 py-2 text-small break-words text-negative">
      {message}
    </p>
  );
}
