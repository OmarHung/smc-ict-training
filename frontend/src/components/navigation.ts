import { OverviewIcon } from "./icons";

/** 側邊欄的導覽設定。新增頁面時只需要改這個檔案。 */

export interface NavItem {
  href: string;
  label: string;
  Icon: typeof OverviewIcon;
}

/** 目前已經實作的頁面。尚未實作的功能不在這裡，也不會有假的頁面。 */
export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/", label: "總覽 Overview", Icon: OverviewIcon },
];

/**
 * 模組 key（來自 `/api/v1/system/info`）對應的頁面路徑。
 * 某個模組的頁面實作完成之後才在這裡登記；沒有登記的模組在側邊欄只顯示狀態，不能點擊。
 */
export const MODULE_ROUTES: Readonly<Record<string, string>> = {};

const ROOT_PATH = "/";

/** 判斷導覽項目是否對應目前的路徑：首頁要完全相同，其他頁面包含子路徑。 */
export function isActivePath(pathname: string | null, href: string): boolean {
  if (pathname === null) {
    return false;
  }
  if (href === ROOT_PATH) {
    return pathname === ROOT_PATH;
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}
