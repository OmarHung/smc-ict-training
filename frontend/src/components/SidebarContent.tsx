import { Suspense, useId } from "react";

import { BrandMark } from "./BrandMark";
import { SidebarModules } from "./SidebarModules";
import { SidebarNav, SidebarNavView } from "./SidebarNav";

type SidebarContentProps = {
  /** 點了連結之後要做的事，手機版的選單用它來關閉自己。 */
  onNavigate?: () => void;
};

/** 側邊欄的內容：產品名稱、已實作的頁面，以及後端回報的模組狀態。桌面與手機版共用。 */
export function SidebarContent({ onNavigate }: SidebarContentProps) {
  // 桌面的側邊欄與手機的選單會同時存在於頁面上，標題的 id 不能寫死。
  const modulesHeadingId = useId();

  return (
    <div className="flex flex-col gap-6 pb-6">
      <div className="flex h-topbar items-center gap-2.5 px-5">
        <BrandMark className="flex-none" />
        <div className="flex flex-col">
          <span className="font-semibold text-ink">SMC / ICT</span>
          <span className="text-small text-muted">AI Trading Research</span>
        </div>
      </div>

      <Suspense fallback={<SidebarNavView activePath={null} />}>
        <SidebarNav onNavigate={onNavigate} />
      </Suspense>

      {/* 頁面都已經列在上面；模組的進度是補充資訊，收起來才不會讓側邊欄太長。 */}
      <section aria-labelledby={modulesHeadingId}>
        <details>
          <summary className="cursor-pointer px-5 pb-2 text-small text-muted hover:text-ink">
            <h2 className="inline" id={modulesHeadingId}>
              模組 Modules
            </h2>
          </summary>
          <SidebarModules onNavigate={onNavigate} />
        </details>
      </section>
    </div>
  );
}
