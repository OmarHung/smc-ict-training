import { describePage, hasNextPage, type PageMeta } from "@/lib/pagination";

import { Button } from "./Button";

type PaginationProps = {
  meta: PageMeta;
  /** 這一頁實際有幾筆。 */
  rowCount: number;
  /** 一頁幾筆：上一頁 / 下一頁各移動這麼多。 */
  pageSize: number;
  /** 新的一頁還沒回來：畫面上是上一頁的內容，先不能再換頁。 */
  isUpdating: boolean;
  onChange: (offset: number) => void;
};

/** 表格下方：這一頁是第幾筆到第幾筆、總共幾筆，以及上一頁 / 下一頁。分頁由後端處理。 */
export function Pagination({ meta, rowCount, pageSize, isUpdating, onChange }: PaginationProps) {
  const previousOffset = Math.max(0, meta.offset - pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-rule px-card py-3">
      <p aria-live="polite" className="figure text-small text-muted">
        {describePage(meta, rowCount)}
      </p>
      <div className="flex items-center gap-6">
        <Button
          disabled={isUpdating || meta.offset === 0}
          onClick={() => onChange(previousOffset)}
          variant="text"
        >
          上一頁
        </Button>
        <Button
          disabled={isUpdating || !hasNextPage(meta)}
          onClick={() => onChange(meta.offset + pageSize)}
          variant="text"
        >
          下一頁
        </Button>
      </div>
    </div>
  );
}
