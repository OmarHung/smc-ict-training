import type { ResourceView } from "@/lib/resourceView";
import type { SystemInfo } from "@/types/system";

import { LockIcon } from "./icons";

/** `unknown`：還沒有從後端取得設定。此時不可以宣稱實盤交易已停用。 */
export type LiveTradingState = "disabled" | "enabled" | "unknown";

const FLAG_PRESENTATION: Record<LiveTradingState, { value: string; className: string }> = {
  // 停用是這個平台的正常狀態，用中性色；一旦顯示為啟用就是需要注意的異常。
  disabled: { value: "DISABLED", className: "bg-raised text-secondary" },
  enabled: { value: "ENABLED", className: "bg-negative-bg text-negative" },
  unknown: { value: "UNKNOWN", className: "bg-raised text-muted" },
};

export function resolveLiveTradingState(view: ResourceView<SystemInfo>): LiveTradingState {
  if (view.kind !== "ready") {
    return "unknown";
  }
  return view.data.live_trading_enabled ? "enabled" : "disabled";
}

type LiveTradingFlagProps = {
  state: LiveTradingState;
};

/** 實盤交易開關的明確標示，內容完全依照後端的 `live_trading_enabled`。 */
export function LiveTradingFlag({ state }: LiveTradingFlagProps) {
  const { value, className } = FLAG_PRESENTATION[state];

  return (
    <span
      className={`figure inline-flex h-6 flex-none items-center gap-1.5 rounded-chip px-2 text-small font-medium whitespace-nowrap ${className}`}
    >
      {state === "disabled" && <LockIcon className="size-3.5 flex-none" />}
      LIVE TRADING: {value}
    </span>
  );
}
