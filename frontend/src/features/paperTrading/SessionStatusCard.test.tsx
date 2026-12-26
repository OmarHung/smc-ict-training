// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  DATA_WARNING,
  FAILED_DETAIL,
  FAILED_MESSAGE,
  NEW_DETAIL,
  RUNNING_DETAIL,
  STOPPED_DETAIL,
  STOPPING_DETAIL,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import type { ApiError } from "@/services/apiError";
import type { PaperSessionDetail } from "@/types/paperTrading";

import { SessionStatusCard } from "./SessionStatusCard";

/** 帳戶處理到 05:00，資料是 05:04:40 取得的：落後不到一根 5 分鐘的 K 線。 */
const FETCHED_AT = Date.parse("2026-12-26T05:04:40Z");
/** 三個多小時之後才取得的資料：帳戶明顯落後。 */
const MUCH_LATER = Date.parse("2026-12-26T08:06:00Z");

function renderCard(
  detail: PaperSessionDetail,
  fetchedAt = FETCHED_AT,
  refreshError: ApiError | null = null,
) {
  return renderWithProviders(
    <SessionStatusCard detail={detail} fetchedAt={fetchedAt} refreshError={refreshError} />,
  );
}

function card(): HTMLElement {
  return screen.getByRole("region", { name: "帳戶狀態 Status" });
}

function facts(): Record<string, string | null | undefined> {
  return Object.fromEntries(
    screen.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]),
  );
}

/** 「處理到 as_of：…」那一行完整的文字。 */
function asOfLine(): string | null | undefined {
  return screen.getByText("處理到 as_of：").parentElement?.textContent;
}

/** 「正在等待 waiting_for：…」那一行完整的文字。 */
function waitingLine(): string | null | undefined {
  return screen.getByText("正在等待 waiting_for：").parentElement?.textContent;
}

describe("SessionStatusCard", () => {
  test.each([
    ["running", RUNNING_DETAIL, "進行中"],
    ["stopping", STOPPING_DETAIL, "停止中"],
    ["stopped", STOPPED_DETAIL, "已停止"],
    ["failed", FAILED_DETAIL, "失敗"],
  ])("labels a %s account with its status", (_status, detail, label) => {
    renderCard(detail);

    expect(within(card()).getByRole("heading", { level: 2 }).parentElement?.textContent).toBe(
      `帳戶狀態 Status${label}`,
    );
  });

  test("says which account it is and how far it has got", () => {
    renderCard(RUNNING_DETAIL);

    expect(facts()).toEqual({
      名稱: "paper-silver-bullet",
      編號: "7b1c8f0e",
      "模式 mode": "paper",
      交易所: "okx",
      標的: "BTC-USDT-SWAP、ETH-USDT-SWAP",
      撮合時間框架: "5m",
      "開始交易 started_at": "2026-12-20 00:00 UTC",
      "到期自動停止 expires_at": "2027-01-19 00:00 UTC",
      "處理到 as_of": "2026-12-26 05:00 UTC",
      "最近一次處理 last_tick_at": "2026-12-26 05:04 UTC",
      "最近一次有新的 K 線 last_advanced_at": "2026-12-26 05:00 UTC",
      "已經處理的次數 ticks": "8,640",
      "連續失敗的次數 consecutive_failures": "0",
      "建立者 requested_by": "admin",
    });
  });

  test("explains that a running account only moves when a candle closes", () => {
    renderCard(RUNNING_DETAIL);

    expect(screen.getByText("進行中：排程定期處理，新的 K 線收盤之後帳戶才會前進。")).toBeTruthy();
    expect(screen.getByRole("button", { name: "停止模擬交易" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "停止 Stop" })).toBeNull();
  });

  test("says how far behind the account was when the data was fetched", () => {
    renderCard(RUNNING_DETAIL);

    expect(asOfLine()).toBe(
      "處理到 as_of：2026-12-26 05:00 UTC（取得資料時落後 5 分，依這台電腦的時鐘）",
    );
    expect(screen.queryByText("落後")).toBeNull();
  });

  test("marks the account as lagging when it is far behind", () => {
    renderCard(RUNNING_DETAIL, MUCH_LATER);

    expect(asOfLine()).toBe(
      "處理到 as_of：2026-12-26 05:00 UTC（取得資料時落後 3 小時 6 分，依這台電腦的時鐘）",
    );
    expect(screen.getByText("落後").parentElement?.textContent).toBe(
      "落後帳戶的內容落後現在很多：下面的數字是 as_of 那一刻的樣子，不是現在的市場。",
    );
  });

  test("shows which market data the account is waiting for", () => {
    renderCard(RUNNING_DETAIL);

    expect(waitingLine()).toBe(
      "正在等待 waiting_for：等待 BTC-USDT-SWAP 5m 在 2026-12-26T05:05:00+00:00 收盤的 K 線",
    );
  });

  test("lists the backend's warnings about the data in full", () => {
    renderCard(RUNNING_DETAIL);

    const warnings = screen.getByRole("note", { name: "市場資料與模型的提醒" });
    expect(within(warnings).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      DATA_WARNING,
    ]);
  });

  test("shows a temporary problem and how many times in a row it has failed", () => {
    renderCard({
      ...RUNNING_DETAIL,
      consecutive_failures: 3,
      error_message: "市場資料還沒到齊：BTC-USDT-SWAP 5m 缺 2 根 K 線",
    });

    const problem = screen.getByText(/最近一次處理遇到問題/).parentElement;
    expect(problem?.textContent).toBe(
      "最近一次處理遇到問題（連續 3 次沒有成功）市場資料還沒到齊：BTC-USDT-SWAP 5m 缺 2 根 K 線",
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("says a newly started account has not processed anything yet", () => {
    renderCard(NEW_DETAIL);

    expect(asOfLine()).toBe(
      "處理到 as_of：還沒有處理過任何一根 K 線",
    );
    expect(facts()["最近一次處理 last_tick_at"]).toBe("—");
    expect(screen.queryByText("正在等待 waiting_for：")).toBeNull();
    expect(screen.queryByRole("note", { name: "市場資料與模型的提醒" })).toBeNull();
  });

  test("says a stop has been requested and offers no second stop", () => {
    renderCard(STOPPING_DETAIL);

    expect(within(card()).getByRole("status").textContent).toBe(
      "停止中：已經要求停止，下一次處理時會以最後一根的收盤價平倉、取消還沒成交的進場單，然後變成已停止。",
    );
    expect(facts()).toMatchObject({
      要求停止的時間: "2026-12-26 05:06 UTC",
      要求停止的人: "admin",
    });
    expect(screen.queryByRole("button", { name: "停止模擬交易" })).toBeNull();
  });

  test("says why and when a stopped account stopped, without a lag", () => {
    renderCard(STOPPED_DETAIL, MUCH_LATER);

    expect(screen.getByText("已停止（使用者停止）：帳戶的內容不會再改變。")).toBeTruthy();
    expect(asOfLine()).toBe("處理到 as_of：2026-12-10 08:00 UTC");
    expect(facts()).toMatchObject({
      "停止的原因 stop_reason": "使用者停止",
      "停止的時間 stopped_at": "2026-12-10 08:00 UTC",
      要求停止的時間: "2026-12-10 07:58 UTC",
      要求停止的人: "admin",
    });
    expect(screen.queryByRole("button", { name: "停止模擬交易" })).toBeNull();
  });

  test("leaves the reason out when a stopped account has none", () => {
    renderCard({ ...STOPPED_DETAIL, stop_reason: null });

    expect(screen.getByText("已停止：帳戶的內容不會再改變。")).toBeTruthy();
  });

  test("shows why a failed account cannot continue and that its records are left as they are", () => {
    renderCard(FAILED_DETAIL);

    expect(screen.getByRole("alert").textContent).toBe(
      `這個模擬交易不能繼續。${FAILED_MESSAGE}已經記錄的內容保持原樣，不會被改寫；下面顯示的是失敗之前記錄下來的內容。`,
    );
    expect(screen.queryByText(/最近一次處理遇到問題/)).toBeNull();
    expect(screen.queryByRole("button", { name: "停止模擬交易" })).toBeNull();
  });

  test("says so when a failed account came with no reason", () => {
    renderCard({ ...FAILED_DETAIL, error_message: null });

    expect(screen.getByRole("alert").textContent).toContain("後端沒有說明原因。");
  });

  test("marks the content as not updated when the last refresh failed", () => {
    renderCard(RUNNING_DETAIL, FETCHED_AT, BACKEND_UNREACHABLE);

    expect(screen.getByText(/無法更新，顯示的是先前取得的資料/).textContent).toBe(
      "無法更新，顯示的是先前取得的資料 (BACKEND_UNREACHABLE)",
    );
  });
});
