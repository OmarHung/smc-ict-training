// @vitest-environment happy-dom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  BACKTEST_PATHS,
  PENDING_JOB,
  RAW_JOBS,
  RAW_OPTIONS,
  TOO_MANY_ACTIVE_RESPONSE,
} from "@/test/backtestFixtures";
import { MARKET_PATHS, MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import { MODELS, TRAINING_PATHS } from "@/test/trainingFixtures";

import { BacktestsDashboard } from "./BacktestsDashboard";

vi.mock("next/link", () => import("@/test/LinkStub"));

/**
 * 整頁的流程：真正的表單與真正的清單放在一起（`BacktestsDashboard.test.tsx` 把表單換成替身）。
 * 確認送出之後新的回測會出現在清單、清單開始自己更新，以及後端拒絕時清單不會多出東西。
 */

const ONLINE: Record<string, StubResponse> = {
  [BACKTEST_PATHS.backtests]: successResponse(RAW_JOBS),
  [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS),
  [MARKET_PATHS.symbols]: successResponse(MARKET_SYMBOLS),
  [TRAINING_PATHS.models]: successResponse(MODELS),
};

const IDLE_SUMMARY = `最近 ${RAW_JOBS.length} 個回測。`;

type FetchMock = ReturnType<typeof stubBackend>;

function jobsPanel() {
  return within(screen.getByRole("region", { name: "回測 Backtests" }));
}

function formPanel() {
  return within(screen.getByRole("region", { name: "建立回測 New Backtest" }));
}

function type(label: string, value: string) {
  fireEvent.change(formPanel().getByLabelText(label), { target: { value } });
}

/** 開啟頁面，等清單與表單都拿到後端的資料，再填好可以送出的最小內容。 */
async function openAndFill(routes: Record<string, StubResponse>) {
  const user = userEvent.setup();
  const fetchMock = stubBackend(routes);
  renderWithProviders(<BacktestsDashboard />);
  await screen.findByText(IDLE_SUMMARY);

  const form = formPanel();
  await user.click(await form.findByRole("checkbox", { name: "order_block_retest_1h（1H）" }));
  await user.click(await form.findByRole("checkbox", { name: "BTC-USDT-SWAP" }));
  type("回測名稱", PENDING_JOB.name);
  type("開始時間 (UTC)", "2026-01-01T00:00");
  type("結束時間 (UTC)", "2026-06-01T00:00");

  return { user, fetchMock };
}

/** 下一個請求（送出的 POST）回這個回應；其他請求照 `routes`。 */
function answerNextRequest(fetchMock: FetchMock, response: StubResponse) {
  fetchMock.mockImplementationOnce(async () =>
    Response.json(response.body, { status: response.status }),
  );
}

function postRequests(fetchMock: FetchMock) {
  return fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BacktestsDashboard with the real form", () => {
  test("puts a newly requested backtest at the top of the list and starts updating by itself", async () => {
    const routes = { ...ONLINE };
    const { user, fetchMock } = await openAndFill(routes);

    // 送出的 POST 回傳新建立的回測；之後重新取得的清單裡有它。
    answerNextRequest(fetchMock, successResponse(PENDING_JOB, 202));
    routes[BACKTEST_PATHS.backtests] = successResponse([PENDING_JOB, ...RAW_JOBS]);
    await user.click(formPanel().getByRole("button", { name: "開始回測" }));

    expect((await formPanel().findByRole("status")).textContent).toContain(
      `已建立回測 ${PENDING_JOB.name}`,
    );
    expect(await jobsPanel().findByText("自動更新中")).toBeTruthy();
    expect(jobsPanel().getByRole("link", { name: PENDING_JOB.name }).getAttribute("href")).toBe(
      `/backtests/${PENDING_JOB.id}`,
    );
    expect(
      await screen.findByText(`最近 ${RAW_JOBS.length + 1} 個回測，其中 1 個進行中。`),
    ).toBeTruthy();
  });

  test("sends the request to the same-origin proxy without any key from the browser", async () => {
    const routes = { ...ONLINE };
    const { user, fetchMock } = await openAndFill(routes);

    answerNextRequest(fetchMock, successResponse(PENDING_JOB, 202));
    routes[BACKTEST_PATHS.backtests] = successResponse([PENDING_JOB, ...RAW_JOBS]);
    await user.click(formPanel().getByRole("button", { name: "開始回測" }));
    await formPanel().findByRole("status");

    const posts = postRequests(fetchMock);
    const [path, init] = posts[0] ?? [];
    const headers = new Headers(init?.headers);
    expect(posts).toHaveLength(1);
    expect(path).toBe(BACKTEST_PATHS.backtests);
    expect(JSON.parse(String(init?.body)).name).toBe(PENDING_JOB.name);
    expect(headers.has("X-API-Key")).toBe(false);
    expect(headers.has("Authorization")).toBe(false);
  });

  test("shows the backend's reason and leaves the list as it was when the queue is full", async () => {
    const { user, fetchMock } = await openAndFill({ ...ONLINE });

    answerNextRequest(fetchMock, TOO_MANY_ACTIVE_RESPONSE);
    await user.click(formPanel().getByRole("button", { name: "開始回測" }));

    const alert = await formPanel().findByRole("alert");
    expect(alert.textContent).toContain(
      "等待中與執行中的回測已經有 20 個（上限 20 個）：請等它們完成再建立新的回測",
    );
    expect(alert.textContent).toContain("TOO_MANY_ACTIVE_BACKTESTS");
    expect(jobsPanel().queryByRole("link", { name: PENDING_JOB.name })).toBeNull();
    expect(jobsPanel().queryByText("自動更新中")).toBeNull();
    expect(screen.getByText(IDLE_SUMMARY)).toBeTruthy();
  });
});
