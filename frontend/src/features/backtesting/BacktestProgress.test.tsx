// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ALREADY_SUCCEEDED_RESPONSE,
  backtestRetryPath,
  FAILED_DETAIL,
  PENDING_DETAIL,
  RETRIED_JOB,
  RULE_DETAIL,
  RUNNING_JOB,
  TOO_MANY_ACTIVE_RESPONSE,
} from "@/test/backtestFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { BACKEND_UNREACHABLE_RESPONSE, stubBackend, successResponse } from "@/test/stubBackend";
import type { BacktestDetail } from "@/types/backtest";

import { BacktestProgress } from "./BacktestProgress";

const CARD = "回測結果 Results";
const POLLING = "自動更新中";

const RUNNING_DETAIL: BacktestDetail = { ...PENDING_DETAIL, ...RUNNING_JOB, results: [] };
/** 後端說已經完成，卻沒有回傳任何策略。 */
const EMPTY_DETAIL: BacktestDetail = { ...RULE_DETAIL, results: [] };

const FAILED_RETRY = backtestRetryPath(FAILED_DETAIL.id);

function renderProgress(job: BacktestDetail, isPolling = false) {
  return renderWithProviders(<BacktestProgress isPolling={isPolling} job={job} />);
}

function card() {
  return screen.getByRole("region", { name: CARD });
}

function progressText(): string | null {
  return within(card()).getByRole("status").textContent;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BacktestProgress", () => {
  test("says a pending backtest has no results yet and that the page keeps itself up to date", () => {
    renderProgress(PENDING_DETAIL, true);

    expect(progressText()).toBe(
      "回測在等待執行，還沒有任何結果。開始執行之後這裡會顯示目前的階段。",
    );
    expect(within(card()).getByText(POLLING)).toBeTruthy();
    expect(card().getAttribute("aria-busy")).toBe("true");
  });

  test("names the stage a running backtest has reached", () => {
    renderProgress(RUNNING_DETAIL, true);

    expect(progressText()).toBe(
      "回測執行中，目前的階段：撮合交易 Simulating。完成之後這裡會顯示績效報告、權益曲線與交易明細。",
    );
  });

  test("does not claim to be updating when polling is not working", () => {
    renderProgress(RUNNING_DETAIL, false);

    expect(screen.queryByText(POLLING)).toBeNull();
    expect(card().getAttribute("aria-busy")).toBe("false");
  });

  test("shows why a failed backtest failed, in the error colour", () => {
    renderProgress(FAILED_DETAIL);

    expect(progressText()).toBe("回測在「偵測 Setup Detecting」這個階段失敗，沒有任何結果。");
    const reason = screen.getByText("BTC-USDT-SWAP 的 5m K 線在回測範圍內沒有資料");
    expect(reason.className).toContain("text-negative");
    expect(screen.queryByText(POLLING)).toBeNull();
  });

  test("shows no error reason for a backtest that has not failed", () => {
    const { container } = renderProgress(PENDING_DETAIL, true);

    expect(container.querySelector(".text-negative")).toBeNull();
  });

  test.each([
    ["pending", PENDING_DETAIL],
    ["running", RUNNING_DETAIL],
    ["failed", FAILED_DETAIL],
  ])("shows no performance figure, table or chart for a %s backtest", (_status, job) => {
    const { container } = renderProgress(job);

    expect(container.querySelector(".figure")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    expect(container.querySelector("canvas")).toBeNull();
    expect(container.textContent).not.toMatch(/\d%/);
  });

  test("offers to run a failed backtest again and to re-dispatch one that is stuck", () => {
    const failed = renderProgress(FAILED_DETAIL);
    expect(screen.getByRole("button").textContent).toBe("重新執行");
    failed.unmount();

    renderProgress(RUNNING_DETAIL, true);
    expect(screen.getByRole("button").textContent).toBe("重新派送");
  });

  test("says so when a finished backtest came back without any strategy, and offers no retry", () => {
    renderProgress(EMPTY_DETAIL);

    expect(progressText()).toBe("回測已經完成，但後端沒有回傳任何策略的結果。");
    expect(screen.queryByRole("button")).toBeNull();
  });

  test("asks the backend to run the failed backtest again", async () => {
    const fetchMock = stubBackend({ [FAILED_RETRY]: successResponse(RETRIED_JOB) });
    renderProgress(FAILED_DETAIL);

    await userEvent.click(screen.getByRole("button", { name: "重新執行" }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [path, init] = fetchMock.mock.calls[0] ?? [];
    expect(path).toBe(FAILED_RETRY);
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeUndefined();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("cannot be pressed twice while the request is on its way", async () => {
    let respond: (response: Response) => void = () => undefined;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          respond = resolve;
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    renderProgress(FAILED_DETAIL);

    await userEvent.click(screen.getByRole("button", { name: "重新執行" }));

    const busy = await screen.findByRole<HTMLButtonElement>("button", { name: "重新執行中…" });
    expect(busy.disabled).toBe(true);
    await userEvent.click(busy);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    respond(Response.json(successResponse(RETRIED_JOB).body));
    const idle = await screen.findByRole<HTMLButtonElement>("button", { name: "重新執行" });
    expect(idle.disabled).toBe(false);
  });

  test("says the queue is full, in the backend's words, when a retry is refused for that reason", async () => {
    stubBackend({ [FAILED_RETRY]: TOO_MANY_ACTIVE_RESPONSE });
    renderProgress(FAILED_DETAIL);

    await userEvent.click(screen.getByRole("button", { name: "重新執行" }));

    const alert = within(await screen.findByRole("alert"));
    expect(alert.getByText("重新執行失敗")).toBeTruthy();
    expect(
      alert.getByText("等待中與執行中的回測已經有 20 個（上限 20 個）：請等它們完成再建立新的回測"),
    ).toBeTruthy();
    expect(alert.getByText("TOO_MANY_ACTIVE_BACKTESTS · HTTP 429")).toBeTruthy();
  });

  test("shows the backend's refusal as it is when the backtest cannot be run again", async () => {
    stubBackend({ [FAILED_RETRY]: ALREADY_SUCCEEDED_RESPONSE });
    renderProgress(FAILED_DETAIL);

    await userEvent.click(screen.getByRole("button", { name: "重新執行" }));

    const alert = within(await screen.findByRole("alert"));
    expect(alert.getByText("重新執行失敗")).toBeTruthy();
    expect(
      alert.getByText(
        "回測 4a29195b-10bb-4fb4-a106-939f2b25c50f 已經完成，結果已經存下來；要換設定或資料，請建立新的回測",
      ),
    ).toBeTruthy();
    expect(alert.getByText("BACKTEST_ALREADY_SUCCEEDED · HTTP 409")).toBeTruthy();
  });

  test("says the backend could not be reached when re-dispatching fails", async () => {
    stubBackend({ [backtestRetryPath(PENDING_DETAIL.id)]: BACKEND_UNREACHABLE_RESPONSE });
    renderProgress(PENDING_DETAIL, true);

    await userEvent.click(screen.getByRole("button", { name: "重新派送" }));

    const alert = within(await screen.findByRole("alert"));
    expect(alert.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "重新派送" }).disabled).toBe(
      false,
    );
  });
});
