import { useId, type ReactNode } from "react";

type CardProps = {
  title: string;
  /** 標題列右側的內容，例如整體狀態或筆數。 */
  aside?: ReactNode;
  /** 區塊正在載入資料時設為 true，輔助科技會知道內容還沒準備好。 */
  isBusy?: boolean;
  className?: string;
  children: ReactNode;
};

/**
 * 內容區塊的外框：比頁面底色更暗的表面加上柔和的陰影，沒有外框線。
 * 標題列有自己的內距，內容區由使用的元件決定內距，表格才能貼齊分隔線。
 */
export function Card({ title, aside, isBusy = false, className = "", children }: CardProps) {
  const headingId = useId();

  return (
    <section
      aria-busy={isBusy}
      aria-labelledby={headingId}
      className={`flex min-w-0 flex-col rounded-card bg-surface shadow-card ${className}`}
    >
      <header className="flex min-h-14 items-center justify-between gap-4 px-card py-3">
        <h2 className="text-card font-semibold" id={headingId}>
          {title}
        </h2>
        {aside}
      </header>
      {children}
    </section>
  );
}
