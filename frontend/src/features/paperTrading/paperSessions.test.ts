import { describe, expect, test } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { ApiError } from "@/services/apiError";
import {
  FAILED_SESSION,
  NEW_SESSION,
  PAPER_SESSIONS,
  RUNNING_SESSION,
  STOPPED_SESSION,
  STOPPING_SESSION,
} from "@/test/paperFixtures";
import type { PaperSession } from "@/types/paperTrading";

import {
  canStopSession,
  describeAsOf,
  describePaperSessions,
  listProgressFacts,
  listStopFacts,
  NOT_PROCESSED_YET,
  resolveFreshness,
  resolveSelectedId,
} from "./paperSessions";

const AS_OF_MS = Date.parse("2026-12-26T05:00:00Z");
const MINUTE_MS = 60_000;

function ready(sessions: readonly PaperSession[]): ResourceView<readonly PaperSession[]> {
  return { kind: "ready", data: sessions, refreshError: null };
}

describe("describePaperSessions", () => {
  test("says it is reading before the list arrives", () => {
    expect(describePaperSessions({ kind: "loading" })).toBe("正在讀取模擬交易帳戶…");
  });

  test("says the list cannot be read when the request failed", () => {
    const error = new ApiError({ code: "BACKEND_UNREACHABLE", message: "連不上", status: 502 });

    expect(describePaperSessions({ kind: "error", error, lastSuccessAt: null })).toBe(
      "目前無法取得模擬交易帳戶。",
    );
  });

  test("says there are none yet and that nothing here is a real order", () => {
    expect(describePaperSessions(ready([]))).toBe(
      "還沒有任何模擬交易帳戶。成交全部是模擬的，系統沒有實盤下單功能。",
    );
  });

  test("counts the accounts and the ones still in progress", () => {
    expect(describePaperSessions(ready(PAPER_SESSIONS))).toBe(
      "最近 3 個模擬交易帳戶，其中 1 個進行中。成交全部是模擬的。",
    );
  });

  test("counts an account that is stopping as still in progress", () => {
    expect(describePaperSessions(ready([STOPPING_SESSION, STOPPED_SESSION]))).toBe(
      "最近 2 個模擬交易帳戶，其中 1 個進行中。成交全部是模擬的。",
    );
  });

  test("says none is in progress when all have ended", () => {
    expect(describePaperSessions(ready([STOPPED_SESSION, FAILED_SESSION]))).toBe(
      "最近 2 個模擬交易帳戶，沒有進行中的。成交全部是模擬的。",
    );
  });
});

describe("resolveSelectedId", () => {
  test("looks at the most recent account when nothing was chosen", () => {
    expect(resolveSelectedId(PAPER_SESSIONS, null)).toBe(RUNNING_SESSION.id);
  });

  test("keeps the account the user chose", () => {
    expect(resolveSelectedId(PAPER_SESSIONS, STOPPED_SESSION.id)).toBe(STOPPED_SESSION.id);
  });

  test("falls back to the most recent account when the chosen one left the list", () => {
    expect(resolveSelectedId(PAPER_SESSIONS, "gone")).toBe(RUNNING_SESSION.id);
  });

  test("has nothing to look at when the list is empty", () => {
    expect(resolveSelectedId([], STOPPED_SESSION.id)).toBeNull();
  });
});

describe("canStopSession", () => {
  test.each([
    ["running", true],
    ["stopping", false],
    ["stopped", false],
    ["failed", false],
  ] as const)("a %s account can be stopped: %s", (status, expected) => {
    expect(canStopSession({ status })).toBe(expected);
  });
});

describe("describeAsOf", () => {
  test("says so when no candle has been processed yet", () => {
    expect(describeAsOf(null)).toBe(NOT_PROCESSED_YET);
  });

  test("shows the moment the account was processed up to", () => {
    expect(describeAsOf("2026-12-26T05:00:00Z")).toBe("2026-12-26 05:00 UTC");
  });
});

describe("resolveFreshness", () => {
  test("reports how far behind the fetch time the account is", () => {
    const freshness = resolveFreshness(RUNNING_SESSION, AS_OF_MS + 4 * MINUTE_MS);

    expect(freshness).toEqual({ lag: "4 分", isStale: false });
  });

  test("flags an account that is far behind", () => {
    const freshness = resolveFreshness(RUNNING_SESSION, AS_OF_MS + 45 * MINUTE_MS);

    expect(freshness).toEqual({ lag: "45 分", isStale: true });
  });

  test("allows more lag on a coarser execution timeframe", () => {
    const hourly = { ...RUNNING_SESSION, execution_timeframe: "1H" };

    expect(resolveFreshness(hourly, AS_OF_MS + 90 * MINUTE_MS)?.isStale).toBe(false);
    expect(resolveFreshness(hourly, AS_OF_MS + 150 * MINUTE_MS)?.isStale).toBe(true);
  });

  test("does not judge a timeframe it does not know", () => {
    const unknown = { ...RUNNING_SESSION, execution_timeframe: "3D" };

    expect(resolveFreshness(unknown, AS_OF_MS + 600 * MINUTE_MS)?.isStale).toBe(false);
  });

  test("never reports a negative lag when the clocks disagree", () => {
    expect(resolveFreshness(RUNNING_SESSION, AS_OF_MS - MINUTE_MS)).toEqual({
      lag: "0 秒",
      isStale: false,
    });
  });

  test("still judges an account that is stopping", () => {
    expect(resolveFreshness(STOPPING_SESSION, AS_OF_MS + 45 * MINUTE_MS)?.isStale).toBe(true);
  });

  test.each([
    ["the account has ended", STOPPED_SESSION, AS_OF_MS],
    ["no candle has been processed yet", NEW_SESSION, AS_OF_MS],
    ["the fetch time is not known", RUNNING_SESSION, 0],
    ["as_of is not a time", { ...RUNNING_SESSION, as_of: "not-a-time" }, AS_OF_MS],
  ])("does not judge when %s", (_label, session, fetchedAt) => {
    expect(resolveFreshness(session, fetchedAt)).toBeNull();
  });
});

describe("listProgressFacts", () => {
  test("lists how far the account has got, straight from the backend", () => {
    expect(listProgressFacts(RUNNING_SESSION)).toEqual([
      { label: "開始交易 started_at", value: "2026-12-20 00:00 UTC" },
      { label: "到期自動停止 expires_at", value: "2027-01-19 00:00 UTC" },
      { label: "處理到 as_of", value: "2026-12-26 05:00 UTC" },
      { label: "最近一次處理 last_tick_at", value: "2026-12-26 05:04 UTC" },
      { label: "最近一次有新的 K 線 last_advanced_at", value: "2026-12-26 05:00 UTC" },
      { label: "已經處理的次數 ticks", value: "8,640" },
      { label: "連續失敗的次數 consecutive_failures", value: "0" },
      { label: "建立者 requested_by", value: "admin" },
    ]);
  });

  test("says nothing was processed yet instead of showing a time", () => {
    const facts = listProgressFacts(NEW_SESSION);

    expect(facts.find((fact) => fact.label === "處理到 as_of")?.value).toBe(NOT_PROCESSED_YET);
    expect(facts.find((fact) => fact.label === "最近一次處理 last_tick_at")?.value).toBe("—");
  });
});

describe("listStopFacts", () => {
  test("is empty while the account is running and nobody asked to stop it", () => {
    expect(listStopFacts(RUNNING_SESSION)).toEqual([]);
  });

  test("shows who asked to stop and when while the account is stopping", () => {
    expect(listStopFacts(STOPPING_SESSION)).toEqual([
      { label: "要求停止的時間", value: "2026-12-26 05:06 UTC" },
      { label: "要求停止的人", value: "admin" },
    ]);
  });

  test("shows the reason and the time once the account has stopped", () => {
    expect(listStopFacts(STOPPED_SESSION)).toEqual([
      { label: "停止的原因 stop_reason", value: "使用者停止" },
      { label: "停止的時間 stopped_at", value: "2026-12-10 08:00 UTC" },
      { label: "要求停止的時間", value: "2026-12-10 07:58 UTC" },
      { label: "要求停止的人", value: "admin" },
    ]);
  });

  test("shows a dash when the backend did not say who asked", () => {
    const facts = listStopFacts({ ...STOPPING_SESSION, stop_requested_by: null });

    expect(facts).toContainEqual({ label: "要求停止的人", value: "—" });
  });

  test("shows only the stop time for an account that failed", () => {
    expect(listStopFacts(FAILED_SESSION)).toEqual([
      { label: "停止的時間 stopped_at", value: "2026-12-10 08:00 UTC" },
    ]);
  });
});
