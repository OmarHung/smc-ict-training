import { formatCount } from "@/lib/format";

import { Button } from "./Button";

/** 多取一筆就知道有沒有下一頁：後端的這些清單不回報總筆數。 */
export function withLookahead(pageSize: number): number {
  return pageSize + 1;
}

type OpenPaginationProps = {
  offset: number;
  /** 後端回傳的筆數（用 `withLookahead` 取的，可能比一頁多一筆）。 */
  fetchedCount: number;
  pageSize: number;
  isUpdating: boolean;
  onChange: (offset: number) => void;
};

/** 不知道總筆數的分頁。只有一頁時不顯示。 */
export function OpenPagination({
  offset,
  fetchedCount,
  pageSize,
  isUpdating,
  onChange,
}: OpenPaginationProps) {
  const hasNext = fetchedCount > pageSize;
  if (offset === 0 && !hasNext) {
    return null;
  }
  const shown = Math.min(fetchedCount, pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-rule px-card py-3">
      <p aria-live="polite" className="figure text-small text-muted">
        {shown === 0
          ? "這一頁沒有資料"
          : `第 ${formatCount(offset + 1)}–${formatCount(offset + shown)} 筆`}
      </p>
      <div className="flex items-center gap-6">
        <Button
          disabled={isUpdating || offset === 0}
          onClick={() => onChange(Math.max(0, offset - pageSize))}
          variant="text"
        >
          上一頁
        </Button>
        <Button
          disabled={isUpdating || !hasNext}
          onClick={() => onChange(offset + pageSize)}
          variant="text"
        >
          下一頁
        </Button>
      </div>
    </div>
  );
}
