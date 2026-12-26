import type { ReactNode } from "react";
import type { UseQueryResult } from "@tanstack/react-query";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { Pagination } from "@/components/Pagination";
import { StaleNotice } from "@/components/StaleNotice";
import { toResourceView } from "@/lib/resourceView";
import type { PaperPage } from "@/services/paperTradingApi";

/** 帳戶底下各個分頁的清單一頁幾筆。 */
export const LEDGER_PAGE_SIZE = 25;

type FailedPagePagingProps = {
  /** 取得失敗的那一頁從第幾筆開始。 */
  offset: number;
  onChange: (offset: number) => void;
};

/**
 * 換到另一頁卻取得失敗時的換頁：先前那一頁還在，讓使用者回得去（重試在上面的錯誤訊息裡）。
 * 這一頁沒有回來就不知道總共幾筆，所以不顯示筆數，「下一頁」也不能按。
 */
function FailedPagePaging({ offset, onChange }: FailedPagePagingProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-rule px-card py-3">
      <p className="text-small text-muted">這一頁沒有取得，不知道後面還有沒有資料。</p>
      <div className="flex items-center gap-6">
        <Button onClick={() => onChange(Math.max(0, offset - LEDGER_PAGE_SIZE))} variant="text">
          上一頁
        </Button>
        <Button disabled variant="text">
          下一頁
        </Button>
      </div>
    </div>
  );
}

type PagedLedgerCardProps<Row> = {
  title: string;
  /** 取得失敗時的說明，例如「無法取得訊號」。 */
  errorTitle: string;
  query: UseQueryResult<PaperPage<Row>>;
  /** 目前這一頁從第幾筆開始（由 0 起算）：這一頁取得失敗時，靠它回到上一頁。 */
  offset: number;
  onPageChange: (offset: number) => void;
  /** 表格上方的說明或篩選條件。 */
  header?: ReactNode;
  /** 表格本身。還在載入時 `rows` 為 null，由表格自己畫佔位。 */
  children: (rows: readonly Row[] | null) => ReactNode;
};

/**
 * 一張分頁的清單（分頁由後端處理）：統一處理載入中、取得失敗、換頁時繼續顯示上一頁，
 * 換到另一頁失敗時可以回到上一頁，以及重新整理失敗但還有舊資料（照常顯示，底部標示沒有更新）。
 */
export function PagedLedgerCard<Row>({
  title,
  errorTitle,
  query,
  offset,
  onPageChange,
  header,
  children,
}: PagedLedgerCardProps<Row>) {
  const view = toResourceView(query, "keep");
  const page = view.kind === "ready" ? view.data : null;

  return (
    <Card isBusy={view.kind === "loading" || query.isPlaceholderData} title={title}>
      {header}
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={() => void query.refetch()}
          title={errorTitle}
        />
      ) : (
        children(page === null ? null : page.data)
      )}
      {page !== null && (
        <Pagination
          isUpdating={query.isPlaceholderData}
          meta={page.meta}
          onChange={onPageChange}
          pageSize={LEDGER_PAGE_SIZE}
          rowCount={page.data.length}
        />
      )}
      {view.kind === "error" && offset > 0 && (
        <FailedPagePaging offset={offset} onChange={onPageChange} />
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
