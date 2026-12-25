"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { isActivePath, NAV_ITEMS } from "./navigation";

type SidebarNavViewProps = {
  /** 目前的路徑；還不知道的時候（prerender 的 fallback）傳 null。 */
  activePath: string | null;
  onNavigate?: () => void;
};

/**
 * 主要導覽。選取的項目只用兩個訊號標示：文字變亮，
 * 以及一條與文字等寬的 1px accent 線 —— 全站的選取狀態都用這個標記。
 */
export function SidebarNavView({ activePath, onNavigate }: SidebarNavViewProps) {
  return (
    <nav aria-label="主要導覽">
      <ul>
        {NAV_ITEMS.map(({ href, label, Icon }) => {
          const isActive = isActivePath(activePath, href);
          const linkTone = isActive ? "text-ink" : "text-secondary hover:text-ink";
          const underline = isActive ? "border-accent" : "border-transparent";

          return (
            <li key={href}>
              <Link
                aria-current={isActive ? "page" : undefined}
                className={`flex h-nav-row items-center gap-2.5 px-5 transition-colors ${linkTone}`}
                href={href}
                onClick={onNavigate}
              >
                <Icon className="flex-none" />
                <span className={`border-b pb-0.5 ${underline}`}>{label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

type SidebarNavProps = {
  onNavigate?: () => void;
};

/** 讀取目前路徑的版本。使用時要包在 Suspense 裡，動態路由的頁面才不會卡住整個外框的 prerender。 */
export function SidebarNav({ onNavigate }: SidebarNavProps) {
  const pathname = usePathname();

  return <SidebarNavView activePath={pathname} onNavigate={onNavigate} />;
}
