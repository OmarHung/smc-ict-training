import type { ReactNode } from "react";

type PageHeaderProps = {
  title: string;
  /** 標題下方的一句結論或說明；內容改變時會通知輔助科技。 */
  summary: string;
  /** 標題列右側的操作，例如重新整理。 */
  actions?: ReactNode;
};

/** 頁面的標題列：頁面名稱、一句說明，以及這一頁的主要操作。 */
export function PageHeader({ title, summary, actions }: PageHeaderProps) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className="text-title font-semibold">{title}</h1>
        <p aria-live="polite" className="text-secondary">
          {summary}
        </p>
      </div>
      {actions !== undefined && <div className="flex items-center gap-4">{actions}</div>}
    </div>
  );
}
