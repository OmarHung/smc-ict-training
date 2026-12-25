import type { ReactNode } from "react";

import type { ResourceView } from "@/lib/resourceView";

import { Card } from "./Card";
import { ErrorState } from "./ErrorState";
import { StaleNotice } from "./StaleNotice";

type ResourceCardProps<T> = {
  title: string;
  /** 取得失敗時的說明，例如「無法取得同步工作」。 */
  errorTitle: string;
  view: ResourceView<T>;
  onRetry: () => void;
  /** 標題列右側的內容，只在有資料時顯示。 */
  aside?: (data: T) => ReactNode;
  className?: string;
  /** 區塊的內容。還在載入時 `data` 為 null，由內容自己決定佔位的樣子。 */
  children: (data: T | null) => ReactNode;
};

/**
 * 顯示一項後端資料的卡片，統一處理三種狀態：
 * 載入中（內容自己畫佔位）、取得失敗（錯誤說明與重試）、
 * 以及重新整理失敗但還有舊資料（照常顯示，底部標示沒有更新）。
 */
export function ResourceCard<T>({
  title,
  errorTitle,
  view,
  onRetry,
  aside,
  className,
  children,
}: ResourceCardProps<T>) {
  return (
    <Card
      aside={view.kind === "ready" ? aside?.(view.data) : undefined}
      className={className}
      isBusy={view.kind === "loading"}
      title={title}
    >
      {view.kind === "error" ? (
        <ErrorState
          error={view.error}
          lastSuccessAt={view.lastSuccessAt}
          onRetry={onRetry}
          title={errorTitle}
        />
      ) : (
        children(view.kind === "ready" ? view.data : null)
      )}
      {view.kind === "ready" && view.refreshError !== null && (
        <StaleNotice code={view.refreshError.code} />
      )}
    </Card>
  );
}
