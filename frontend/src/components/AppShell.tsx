import type { ReactNode } from "react";

import { SidebarContent } from "./SidebarContent";
import { TopBar } from "./TopBar";

const MAIN_CONTENT_ID = "main-content";

type AppShellProps = {
  children: ReactNode;
};

/**
 * 所有頁面共用的外框：左側 Sidebar、上方狀態列、右下是頁面內容。
 * 三個區域共用同一個底色，只用 1px 的線分隔。
 * 寬度小於 lg 時側邊欄收進狀態列的選單按鈕。
 */
export function AppShell({ children }: AppShellProps) {
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[var(--spacing-sidebar)_minmax(0,1fr)]">
      <a
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-20 focus:bg-raised focus:px-3 focus:py-2"
        href={`#${MAIN_CONTENT_ID}`}
      >
        跳到主要內容
      </a>
      <aside className="sticky top-0 hidden h-dvh overflow-y-auto border-r border-border lg:block">
        <SidebarContent />
      </aside>
      <div className="flex min-h-dvh min-w-0 flex-col">
        <TopBar />
        <main className="flex-1 p-4 sm:p-canvas" id={MAIN_CONTENT_ID}>
          {children}
        </main>
      </div>
    </div>
  );
}
