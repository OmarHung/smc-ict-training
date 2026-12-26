import type { Fact } from "@/components/FactList";
import { formatDuration } from "@/features/backtesting/backtestFormat";
import { isPaperActive } from "@/hooks/usePaperTrading";
import { EMPTY_VALUE, formatCount, formatUtcMinute } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import { timeframeDurationMs } from "@/lib/timeframes";
import type { PaperSession } from "@/types/paperTrading";

import { momentOrEmpty } from "./paperFormat";
import { describeStopReason } from "./paperLabels";

/**
 * 模擬交易帳戶的狀態怎麼說明：選的是哪一個、處理到哪裡、有沒有落後。
 * 這裡只把後端的值整理成文字，不推論任何績效上的結論。
 */

const MS_PER_SECOND = 1_000;
const MS_PER_MINUTE = 60_000;

/** 落後超過幾根 K 線算「落後很多」：正常情況下帳戶最多落後一根再加上資料到齊的時間。 */
const STALE_AFTER_BARS = 2;

/** 再短的時間框架，落後不到這麼久都不算異常（資料收集與排程本身就需要時間）。 */
const MIN_STALE_LAG_MS = 10 * MS_PER_MINUTE;

export const NOT_PROCESSED_YET = "還沒有處理過任何一根 K 線";

/** 頁首的一句話：有幾個帳戶、幾個還在進行。 */
export function describePaperSessions(view: ResourceView<readonly PaperSession[]>): string {
  if (view.kind === "loading") {
    return "正在讀取模擬交易帳戶…";
  }
  if (view.kind === "error") {
    return "目前無法取得模擬交易帳戶。";
  }
  if (view.data.length === 0) {
    return "還沒有任何模擬交易帳戶。成交全部是模擬的，系統沒有實盤下單功能。";
  }
  const active = view.data.filter(isPaperActive).length;
  const progress = active === 0 ? "，沒有進行中的" : `，其中 ${formatCount(active)} 個進行中`;
  return `最近 ${formatCount(view.data.length)} 個模擬交易帳戶${progress}。成交全部是模擬的。`;
}

/**
 * 要看哪一個帳戶：使用者選的那一個還在清單裡就用它，否則是清單的第一個（最近建立的）。
 * 清單是空的時候是 null。
 */
export function resolveSelectedId(
  sessions: readonly Pick<PaperSession, "id">[],
  selectedId: string | null,
): string | null {
  if (selectedId !== null && sessions.some((session) => session.id === selectedId)) {
    return selectedId;
  }
  return sessions[0]?.id ?? null;
}

/** 只有進行中的帳戶可以要求停止；停止中的已經要求過了，結束的不能再停止。 */
export function canStopSession(session: Pick<PaperSession, "status">): boolean {
  return session.status === "running";
}

/** 帳戶處理到哪一刻；還沒處理過任何一根 K 線時直接說出來。 */
export function describeAsOf(asOf: string | null): string {
  return asOf === null ? NOT_PROCESSED_YET : formatUtcMinute(asOf);
}

/** 帳戶的內容比取得資料的那一刻落後多少。 */
export interface PaperFreshness {
  /** 落後的時間，已經整理成文字（例如 `7 分`）。 */
  lag: string;
  /** 落後超過正常的範圍：畫面要明顯標示。 */
  isStale: boolean;
}

type FreshnessSource = Pick<PaperSession, "status" | "as_of" | "execution_timeframe">;

/**
 * 進行中的帳戶處理到的時間（`as_of`）比取得資料的那一刻落後多少。
 * 已經結束的帳戶、還沒處理過任何一根 K 線、或不知道資料是什麼時候取得的，都不判斷（null）。
 *
 * @param fetchedAt 這份資料是什麼時候從後端取得的（epoch 毫秒，瀏覽器的時鐘）；還沒取得時是 0
 */
export function resolveFreshness(session: FreshnessSource, fetchedAt: number): PaperFreshness | null {
  if (!isPaperActive(session) || session.as_of === null || fetchedAt <= 0) {
    return null;
  }
  const asOf = Date.parse(session.as_of);
  if (Number.isNaN(asOf)) {
    return null;
  }
  const lagMs = Math.max(0, fetchedAt - asOf);
  // 不認得的撮合時間框架不知道一根有多長，就不判斷有沒有落後。
  const barMs = timeframeDurationMs(session.execution_timeframe);
  const isStale = barMs !== null && lagMs > Math.max(STALE_AFTER_BARS * barMs, MIN_STALE_LAG_MS);

  return { lag: formatDuration(lagMs / MS_PER_SECOND), isStale };
}

/** 帳戶的進度：什麼時候開始、處理到哪裡、排程處理了幾次、有沒有連續失敗。 */
export function listProgressFacts(session: PaperSession): Fact[] {
  return [
    { label: "開始交易 started_at", value: formatUtcMinute(session.started_at) },
    { label: "到期自動停止 expires_at", value: formatUtcMinute(session.expires_at) },
    { label: "處理到 as_of", value: describeAsOf(session.as_of) },
    { label: "最近一次處理 last_tick_at", value: momentOrEmpty(session.last_tick_at) },
    { label: "最近一次有新的 K 線 last_advanced_at", value: momentOrEmpty(session.last_advanced_at) },
    { label: "已經處理的次數 ticks", value: formatCount(session.ticks) },
    {
      label: "連續失敗的次數 consecutive_failures",
      value: formatCount(session.consecutive_failures),
    },
    { label: "建立者 requested_by", value: session.requested_by },
  ];
}

/** 帳戶怎麼停止的；還在進行、沒有人要求停止時是空的清單。 */
export function listStopFacts(session: PaperSession): Fact[] {
  const requested: Fact[] =
    session.stop_requested_at === null
      ? []
      : [
          { label: "要求停止的時間", value: formatUtcMinute(session.stop_requested_at) },
          { label: "要求停止的人", value: session.stop_requested_by ?? EMPTY_VALUE },
        ];
  const reason: Fact[] =
    session.stop_reason === null
      ? []
      : [{ label: "停止的原因 stop_reason", value: describeStopReason(session.stop_reason) }];
  const stopped: Fact[] =
    session.stopped_at === null
      ? []
      : [{ label: "停止的時間 stopped_at", value: formatUtcMinute(session.stopped_at) }];

  return [...reason, ...stopped, ...requested];
}
