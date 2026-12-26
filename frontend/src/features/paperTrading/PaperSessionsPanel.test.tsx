// @vitest-environment happy-dom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  FAILED_ID,
  FAILED_MESSAGE,
  NEW_SESSION,
  PAPER_SESSIONS,
  RUNNING_ID,
  RUNNING_SESSION,
  STOPPED_ID,
  STOPPED_SESSION,
  STOPPING_SESSION,
} from "@/test/paperFixtures";
import type { PaperSession } from "@/types/paperTrading";

import { PaperSessionsPanel } from "./PaperSessionsPanel";

type SessionsView = ResourceView<readonly PaperSession[]>;

function ready(sessions: readonly PaperSession[]): SessionsView {
  return { kind: "ready", data: sessions, refreshError: null };
}

type PanelOptions = {
  view?: SessionsView;
  selectedId?: string | null;
  isPolling?: boolean;
  onSelect?: (sessionId: string) => void;
  onRetry?: () => void;
};

function renderPanel({
  view = ready(PAPER_SESSIONS),
  selectedId = RUNNING_ID,
  isPolling = false,
  onSelect = vi.fn(),
  onRetry = vi.fn(),
}: PanelOptions = {}) {
  return render(
    <PaperSessionsPanel
      isPolling={isPolling}
      onRetry={onRetry}
      onSelect={onSelect}
      selectedId={selectedId}
      view={view}
    />,
  );
}

function card(): HTMLElement {
  return screen.getByRole("region", { name: "模擬交易帳戶 Accounts" });
}

/** 主列（有「檢視」按鈕的列）。 */
function rows(): (string | null)[][] {
  return within(screen.getByRole("group", { name: "模擬交易帳戶" }))
    .getAllByRole("row")
    .filter((row) => within(row).queryByRole("button") !== null)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

/** 一長串帳戶，用來測試「顯示全部」。 */
function manySessions(count: number): PaperSession[] {
  return Array.from({ length: count }, (_, index) => ({
    ...STOPPED_SESSION,
    id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
    name: `paper-${index}`,
  }));
}

const LIMIT_NOTE = "只顯示最近建立的 50 個帳戶；更早建立的帳戶不在這份清單裡。";

describe("PaperSessionsPanel", () => {
  test("says only the 50 most recent accounts are listed when the list comes back full", () => {
    renderPanel({ view: ready(manySessions(50)) });

    expect(screen.getByRole("note").textContent).toBe(LIMIT_NOTE);
  });

  test("keeps saying so after every row is shown", async () => {
    const user = userEvent.setup();
    renderPanel({ view: ready(manySessions(50)) });

    await user.click(screen.getByRole("button", { name: "顯示全部 50 筆" }));

    expect(screen.getByRole("note").textContent).toBe(LIMIT_NOTE);
  });

  test("says nothing about a limit when fewer accounts come back", () => {
    renderPanel({ view: ready(manySessions(49)) });

    expect(screen.queryByRole("note")).toBeNull();
    expect(screen.queryByText(LIMIT_NOTE)).toBeNull();
  });

  test("shows no values while the list is loading", () => {
    renderPanel({ view: { kind: "loading" }, selectedId: null });

    expect(card().getAttribute("aria-busy")).toBe("true");
    expect(screen.queryAllByRole("cell")).toEqual([]);
    expect(screen.queryByRole("button")).toBeNull();
  });

  test("lists each account with its status, when it started, how far it got and its equity", () => {
    renderPanel();

    expect(
      within(screen.getByRole("group", { name: "模擬交易帳戶" }))
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["名稱", "狀態", "處理到", "權益", "報酬率", "檢視"]);
    expect(rows()).toEqual([
      [
        "paper-silver-bullet7b1c8f0e",
        "進行中",
        "2026-12-26 05:00 UTC開始於 2026-12-20 00:00 UTC",
        "10,168.25",
        "+1.68%",
        "檢視中",
      ],
      [
        "paper-stopped2e4f7a90",
        "已停止使用者停止",
        "2026-12-10 08:00 UTC開始於 2026-12-01 00:00 UTC",
        "9,871.40",
        "-1.29%",
        "檢視",
      ],
      [
        "paper-failed9a3d5c71",
        "失敗",
        "2026-12-10 08:00 UTC開始於 2026-12-01 00:00 UTC",
        "9,871.40",
        "-1.29%",
        "檢視",
      ],
    ]);
  });

  test("fits beside the start form without hiding a column behind the pinned one", () => {
    // 帳戶清單在 1440px 寬的畫面上只有約 740px：表格的最小寬度超過它時，
    // 最後幾欄會被固定在右邊的「檢視」蓋住，要水平捲動才看得到。
    renderPanel();

    const table = within(screen.getByRole("group", { name: "模擬交易帳戶" })).getByRole("table");
    expect(table.className).toContain("min-w-160");
  });

  test("marks an account that is stopping", () => {
    renderPanel({ view: ready([STOPPING_SESSION]) });

    expect(rows()[0]?.[1]).toBe("停止中");
  });

  test("shows a dash, not a zero return, for an account that has not processed anything", () => {
    renderPanel({ view: ready([NEW_SESSION]), selectedId: NEW_SESSION.id });

    const [cells] = rows();
    expect(cells?.[2]).toMatch(/^還沒有處理過任何一根 K 線開始於 /);
    expect(cells?.[4]).toBe("—");
  });

  test("does not colour equity or return as a profit or a loss", () => {
    const { container } = renderPanel();

    expect(container.querySelector(".text-positive-ink")).toBeNull();
    const figures = [screen.getByText("+1.68%"), ...screen.getAllByText("-1.29%")];
    expect(figures.map((figure) => figure.className.includes("text-ink"))).toEqual([
      true,
      true,
      true,
    ]);
  });

  test("shows why a failed account stopped under its row, in red", () => {
    renderPanel();

    const problem = screen.getByText(FAILED_MESSAGE);
    expect(problem.className).toContain("text-negative");
  });

  test("shows a temporary problem of a running account in amber", () => {
    const message = "市場資料還沒到齊";
    renderPanel({ view: ready([{ ...RUNNING_SESSION, error_message: message }]) });

    expect(screen.getByText(message).className).toContain("text-warning");
  });

  test("marks which account is being viewed", () => {
    renderPanel({ selectedId: STOPPED_ID });

    const pressed = screen
      .getAllByRole("button", { pressed: true })
      .map((button) => button.getAttribute("aria-label"));
    expect(pressed).toEqual(["檢視 paper-stopped"]);
    expect(screen.getByRole("button", { name: "檢視 paper-stopped" }).textContent).toBe("檢視中");
    expect(screen.getByRole("button", { name: "檢視 paper-silver-bullet" }).textContent).toBe(
      "檢視",
    );
  });

  test("selects the account whose button is pressed", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    renderPanel({ onSelect });

    await user.click(screen.getByRole("button", { name: "檢視 paper-failed" }));

    expect(onSelect).toHaveBeenCalledExactlyOnceWith(FAILED_ID);
  });

  test("says the list is updating on its own while an account is in progress", () => {
    renderPanel({ isPolling: true });

    expect(within(card()).getByText("自動更新中")).toBeTruthy();
    expect(screen.queryByText(/最近 .* 個帳戶/)).toBeNull();
  });

  test("shows how many accounts there are when nothing is in progress", () => {
    renderPanel({ view: ready([STOPPED_SESSION]), selectedId: STOPPED_ID });

    expect(screen.getByText(/最近/).textContent).toBe("最近 1 個帳戶");
    expect(screen.queryByText("自動更新中")).toBeNull();
  });

  test("says there are no accounts yet and how to start one", () => {
    renderPanel({ view: ready([]), selectedId: null });

    expect(
      screen.getByText("還沒有任何模擬交易帳戶。用「開始模擬交易」表單開始第一個。"),
    ).toBeTruthy();
    expect(screen.queryByText(/最近/)).toBeNull();
  });

  test("lists only the most recent eight until asked for all of them", async () => {
    const user = userEvent.setup();
    renderPanel({ view: ready(manySessions(10)), selectedId: null });
    expect(rows()).toHaveLength(8);

    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(rows()).toHaveLength(10);

    await user.click(screen.getByRole("button", { name: "只顯示最近 8 筆" }));

    expect(rows()).toHaveLength(8);
  });

  test("offers no toggle when every account already fits", () => {
    renderPanel();

    expect(screen.queryByRole("button", { name: /顯示全部/ })).toBeNull();
  });

  test("shows the error and offers a retry when the list cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    renderPanel({
      view: { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null },
      selectedId: null,
      onRetry,
    });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得模擬交易帳戶")).toBeTruthy();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("keeps the list and says it was not updated when a refresh failed", () => {
    renderPanel({
      view: { kind: "ready", data: PAPER_SESSIONS, refreshError: BACKEND_UNREACHABLE },
    });

    expect(rows()).toHaveLength(3);
    expect(screen.getByText(/無法更新，顯示的是先前取得的資料/)).toBeTruthy();
  });
});
