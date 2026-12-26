// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  commandResponse,
  FAILED_SESSION,
  NOT_ACTIVE_RESPONSE,
  PAPER_PATHS,
  RUNNING_ID,
  RUNNING_SESSION,
  STOPPED_SESSION,
  STOPPING_SESSION,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { countRequests, stubBackend, type StubResponse } from "@/test/stubBackend";
import type { PaperSession } from "@/types/paperTrading";

import { StopSessionButton } from "./StopSessionButton";

const STOP = "停止模擬交易";
const CONFIRMATION = "確認停止模擬交易";
const CONFIRMATION_MESSAGE =
  "確定要停止 paper-silver-bullet？下一次處理時會以最後一根的收盤價平倉、取消還沒成交的進場單；停止之後不能再繼續。";

function stopButton(): HTMLElement {
  return screen.getByRole("button", { name: STOP });
}

function confirmation(): HTMLElement | null {
  return screen.queryByRole("alertdialog", { name: CONFIRMATION });
}

function renderButton(
  session: PaperSession = RUNNING_SESSION,
  response: StubResponse = commandResponse(STOPPING_SESSION, 202),
) {
  const fetchMock = stubBackend({ [PAPER_PATHS.stop]: response });
  const view = renderWithProviders(<StopSessionButton session={session} />);
  return { fetchMock, ...view };
}

function sentBodies(fetchMock: ReturnType<typeof stubBackend>): unknown[] {
  return fetchMock.mock.calls.map(([, init]) => JSON.parse(String(init?.body)));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StopSessionButton", () => {
  test("offers to stop an account that is running", () => {
    renderButton();

    expect(screen.getByRole("button", { name: STOP })).toBeTruthy();
  });

  test.each([
    ["is already stopping", STOPPING_SESSION],
    ["has stopped", STOPPED_SESSION],
    ["has failed", FAILED_SESSION],
  ])("offers nothing for an account that %s", (_label, session) => {
    const { container } = renderButton(session);

    expect(screen.queryByRole("button")).toBeNull();
    expect(container.textContent).toBe("");
  });

  test("asks for confirmation and sends nothing on the first press", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderButton();

    await user.click(screen.getByRole("button", { name: STOP }));

    expect(confirmation()?.textContent).toContain(CONFIRMATION_MESSAGE);
    expect(screen.queryByRole("button", { name: STOP })).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("reads the confirmation message out when it appears", async () => {
    const user = userEvent.setup();
    renderButton();

    await user.click(stopButton());

    const describedBy = confirmation()?.getAttribute("aria-describedby") ?? "";
    expect(document.getElementById(describedBy)?.textContent).toBe(CONFIRMATION_MESSAGE);
  });

  test("puts the focus on Cancel, so a stray Enter does not stop the account", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderButton();

    await user.click(stopButton());

    expect(document.activeElement).toBe(screen.getByRole("button", { name: "取消" }));
    await user.keyboard("{Enter}");
    expect(confirmation()).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("returns the focus to the stop button when cancelled", async () => {
    const user = userEvent.setup();
    renderButton();
    await user.click(stopButton());

    await user.click(screen.getByRole("button", { name: "取消" }));

    expect(document.activeElement).toBe(stopButton());
  });

  test("treats Escape as Cancel", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderButton();
    await user.click(stopButton());

    await user.keyboard("{Escape}");

    expect(confirmation()).toBeNull();
    expect(document.activeElement).toBe(stopButton());
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("leaves the confirmation open for any other key", async () => {
    const user = userEvent.setup();
    renderButton();
    await user.click(stopButton());

    await user.keyboard("a");

    expect(confirmation()).not.toBeNull();
  });

  test("keeps the focus where the outcome is announced once confirmed", async () => {
    const user = userEvent.setup();
    renderButton();
    await user.click(stopButton());

    await user.click(screen.getByRole("button", { name: "確定停止" }));

    const outcome = await screen.findByRole("status");
    expect(document.activeElement).not.toBe(document.body);
    expect(document.activeElement?.contains(outcome)).toBe(true);
  });

  test("goes back to the button without sending anything when cancelled", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderButton();
    await user.click(screen.getByRole("button", { name: STOP }));

    await user.click(screen.getByRole("button", { name: "取消" }));

    expect(confirmation()).toBeNull();
    expect(screen.getByRole("button", { name: STOP })).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("names the account to stop once confirmed and says the backend accepted it", async () => {
    const user = userEvent.setup();
    const { fetchMock } = renderButton();
    await user.click(screen.getByRole("button", { name: STOP }));

    await user.click(screen.getByRole("button", { name: "確定停止" }));

    expect((await screen.findByRole("status")).textContent).toBe("後端已經接受停止的要求。");
    expect(countRequests(fetchMock, PAPER_PATHS.stop)).toBe(1);
    expect(sentBodies(fetchMock)).toEqual([{ session_id: RUNNING_ID }]);
  });

  test("says so when the worker could not be told to act right away", async () => {
    const user = userEvent.setup();
    renderButton(RUNNING_SESSION, commandResponse(STOPPING_SESSION, 202, false));
    await user.click(screen.getByRole("button", { name: STOP }));

    await user.click(screen.getByRole("button", { name: "確定停止" }));

    expect((await screen.findByRole("status")).textContent).toBe(
      "後端已經接受停止的要求。沒有成功通知背景工作立刻處理，排程下一次執行時才會平倉。",
    );
  });

  test("shows the backend's own error when it refuses, and lets the user try again", async () => {
    const user = userEvent.setup();
    renderButton(RUNNING_SESSION, NOT_ACTIVE_RESPONSE);
    await user.click(screen.getByRole("button", { name: STOP }));

    await user.click(screen.getByRole("button", { name: "確定停止" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe(
      "停止模擬交易的請求失敗這個模擬交易已經結束，不能再停止PAPER_SESSION_NOT_ACTIVE · HTTP 409",
    );
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("button", { name: STOP })).toBeTruthy();
  });

  test("cannot be pressed again while the request is on its way", async () => {
    const user = userEvent.setup();
    const pending = new Promise<Response>(() => {});
    vi.stubGlobal("fetch", vi.fn(() => pending));
    renderWithProviders(<StopSessionButton session={RUNNING_SESSION} />);
    await user.click(screen.getByRole("button", { name: STOP }));

    await user.click(screen.getByRole("button", { name: "確定停止" }));

    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "送出中…" });
    await waitFor(() => expect(button.disabled).toBe(true));
  });
});
