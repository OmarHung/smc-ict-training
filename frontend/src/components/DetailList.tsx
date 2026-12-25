import type { ReactNode } from "react";

/**
 * 明細區塊共用的排版：一段一個小標題，底下是「名稱：值」的清單。
 * 分析紀錄與資料集版本的明細都用它。
 */

/** `<dl>` 的格線：手機一欄，寬螢幕最多四欄。 */
export const DETAIL_GRID = "grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2 xl:grid-cols-4";

type DetailItemProps = {
  label: string;
  children: ReactNode;
};

/** 清單裡的一項，放在 `<dl>` 裡面。 */
export function DetailItem({ label, children }: DetailItemProps) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="text-small text-muted">{label}</dt>
      <dd className="min-w-0 text-secondary">{children}</dd>
    </div>
  );
}

type DetailSectionProps = {
  title: string;
  /** 標題的層級：預設是卡片標題的下一層；放在另一段裡面時用再下一層。 */
  heading?: "h3" | "h4";
  className?: string;
  children: ReactNode;
};

/** 明細裡的一段：小標題加上內容。 */
export function DetailSection({
  title,
  heading: Heading = "h3",
  className = "",
  children,
}: DetailSectionProps) {
  return (
    <div className={`flex min-w-0 flex-col gap-3 ${className}`}>
      <Heading className="text-small font-medium text-ink">{title}</Heading>
      {children}
    </div>
  );
}
