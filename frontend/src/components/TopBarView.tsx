import type { ReactNode } from "react";

import { EMPTY_VALUE } from "@/lib/format";
import { SYSTEM_STATUS_PRESENTATION, type SystemStatus } from "@/lib/status";

import { LiveTradingFlag, type LiveTradingState } from "./LiveTradingFlag";
import { StatusBadge } from "./StatusBadge";

type StatusCellProps = {
  label: string;
  className?: string;
  children: ReactNode;
};

/** 狀態列的一格：小標籤在上、值在下。 */
function StatusCell({ label, className = "", children }: StatusCellProps) {
  return (
    <div className={`flex flex-col justify-center gap-0.5 py-2 pr-6 ${className}`}>
      <dt className="text-small text-muted">{label}</dt>
      <dd className="flex min-h-5 items-center whitespace-nowrap text-ink">{children}</dd>
    </div>
  );
}

type TopBarViewProps = {
  systemStatus: SystemStatus;
  /** 還沒有從後端取得時為 null，畫面顯示破折號。 */
  environment: string | null;
  version: string | null;
  liveTrading: LiveTradingState;
  /** 監控的警示數量（連到監控頁）。 */
  alerts?: ReactNode;
  /** 手機版的選單按鈕。 */
  mobileNav?: ReactNode;
};

/**
 * 上方狀態列：整體系統狀態、監控、環境、版本，以及實盤交易開關。
 *
 * - 桌面（lg 以上）是一列 64px：狀態在左，實盤交易開關在右。
 * - 手機與平板拆成兩列：第一列是選單、產品名稱與實盤交易開關，第二列是狀態。
 *   實盤交易開關放在第一列，任何寬度都完整顯示，不會被捲到畫面外。
 */
export function TopBarView({
  systemStatus,
  environment,
  version,
  liveTrading,
  alerts,
  mobileNav,
}: TopBarViewProps) {
  return (
    <header className="sticky top-0 z-10 flex flex-wrap items-stretch border-b border-border bg-ground lg:h-topbar lg:flex-nowrap">
      {/* 桌面有側邊欄，不需要選單按鈕與這裡的產品名稱。 */}
      <div className="flex h-14 items-center gap-1 pl-1 lg:hidden">
        {mobileNav}
        <span className="font-semibold">SMC / ICT</span>
      </div>

      <dl className="order-last flex basis-full items-stretch overflow-x-auto border-t border-border pl-4 sm:pl-canvas lg:order-none lg:basis-auto lg:border-t-0">
        <StatusCell label="系統狀態">
          <StatusBadge {...SYSTEM_STATUS_PRESENTATION[systemStatus]} />
        </StatusCell>
        {alerts !== undefined && (
          <StatusCell className="border-l border-border pl-6" label="監控">
            {alerts}
          </StatusCell>
        )}
        <StatusCell className="border-l border-border pl-6" label="環境">
          {environment ?? <span className="text-muted">{EMPTY_VALUE}</span>}
        </StatusCell>
        <StatusCell className="border-l border-border pl-6" label="版本">
          {version === null ? (
            <span className="text-muted">{EMPTY_VALUE}</span>
          ) : (
            <span className="figure">{version}</span>
          )}
        </StatusCell>
      </dl>

      <div className="ml-auto flex h-14 items-center px-4 sm:px-canvas lg:h-auto lg:border-l lg:border-border">
        <LiveTradingFlag state={liveTrading} />
      </div>
    </header>
  );
}
