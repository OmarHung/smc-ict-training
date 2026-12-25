"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { findActiveHref, NAV_ITEMS, NAV_SECTIONS, type NavItem } from "./navigation";

const NAV_HREFS = NAV_ITEMS.map((item) => item.href);

type NavLinkProps = {
  item: NavItem;
  isActive: boolean;
  onNavigate?: () => void;
};

/**
 * 選取的項目只用兩個訊號標示：文字變亮，
 * 以及一條與文字等寬的 1px accent 線 —— 全站的選取狀態都用這個標記。
 */
function NavLink({ item, isActive, onNavigate }: NavLinkProps) {
  const { href, label, Icon } = item;
  const linkTone = isActive ? "text-ink" : "text-secondary hover:text-ink";
  const underline = isActive ? "border-accent" : "border-transparent";

  return (
    <li>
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
}

type SidebarNavViewProps = {
  /** 目前的路徑；還不知道的時候（prerender 的 fallback）傳 null。 */
  activePath: string | null;
  onNavigate?: () => void;
};

/** 主要導覽：已實作的頁面，依區段分組。 */
export function SidebarNavView({ activePath, onNavigate }: SidebarNavViewProps) {
  const activeHref = findActiveHref(activePath, NAV_HREFS);

  return (
    <nav aria-label="主要導覽" className="flex flex-col gap-6">
      {NAV_SECTIONS.map((section) => (
        <div className="flex flex-col gap-2" key={section.title ?? ""}>
          {section.title !== null && (
            <h2 className="px-5 text-small text-muted">{section.title}</h2>
          )}
          <ul>
            {section.items.map((item) => (
              <NavLink
                isActive={item.href === activeHref}
                item={item}
                key={item.href}
                onNavigate={onNavigate}
              />
            ))}
          </ul>
        </div>
      ))}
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
