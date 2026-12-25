// @vitest-environment happy-dom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { MARKET_PATHS, MARKET_SYMBOLS, RUNNING_JOB } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import type { MarketSymbol } from "@/types/market";

import { SyncForm } from "./SyncForm";

const READY: ResourceView<readonly MarketSymbol[]> = {
  kind: "ready",
  data: MARKET_SYMBOLS,
  refreshError: null,
};

const CREATED: StubResponse = successResponse([RUNNING_JOB], 202);

function errorResponse(
  status: number,
  code: string,
  message: string,
  details: unknown = null,
): StubResponse {
  return { status, body: { success: false, data: null, error: { code, message, details }, meta: null } };
}

function renderForm(view: ResourceView<readonly MarketSymbol[]> = READY, onRetrySymbols = vi.fn()) {
  renderWithProviders(<SyncForm onRetrySymbols={onRetrySymbols} symbolsView={view} />);
}

/** 送到後端的 body；沒有送出過請求時為 undefined。 */
function sentBodies(fetchMock: ReturnType<typeof stubBackend>): unknown[] {
  return fetchMock.mock.calls
    .filter(([path]) => path === MARKET_PATHS.sync)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

async function chooseBtcHourly(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));
  await user.click(screen.getByRole("checkbox", { name: "1H" }));
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name: /建立同步工作|送出中/ });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SyncForm", () => {
  test("offers the symbols the backend lists and starts with candles in incremental mode", () => {
    renderForm();

    const symbols = within(screen.getByRole("group", { name: "標的" })).getAllByRole("checkbox");
    expect(symbols.map((box) => box.getAttribute("value"))).toEqual([
      "okx:BTC-USDT-SWAP",
      "okx:ETH-USDT-SWAP",
    ]);
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "K 線" }).checked).toBe(true);
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "增量 incremental" }).checked).toBe(
      true,
    );
    expect(screen.queryByLabelText("開始時間 (UTC)")).toBeNull();
  });

  test("points out what is missing and sends nothing when the form is incomplete", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: CREATED });
    renderForm();

    await user.click(submitButton());

    const alerts = screen.getAllByRole("alert").map((alert) => alert.textContent);
    expect(alerts).toEqual(["請至少選擇一個標的。", "同步 K 線時請至少選擇一個時間框架。"]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("clears a field error as soon as the field is filled in", async () => {
    const user = userEvent.setup();
    stubBackend({ [MARKET_PATHS.sync]: CREATED });
    renderForm();
    await user.click(submitButton());

    await chooseBtcHourly(user);

    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("sends an incremental request without any time range", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: CREATED });
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        exchange: "okx",
        symbols: ["BTC-USDT-SWAP"],
        timeframes: ["1H"],
        data_types: ["candles"],
        mode: "incremental",
      },
    ]);
  });

  test("says how many jobs the backend created, counted from its response", async () => {
    const user = userEvent.setup();
    const created = [RUNNING_JOB, { ...RUNNING_JOB, id: "second-job", timeframe: "4H" }];
    stubBackend({ [MARKET_PATHS.sync]: successResponse(created, 202) });
    renderForm();
    await chooseBtcHourly(user);
    await user.click(screen.getByRole("checkbox", { name: "ETH-USDT-SWAP" }));
    await user.click(screen.getByRole("checkbox", { name: "4H" }));

    await user.click(submitButton());

    // 勾了 2 個標的 × 2 個時間框架，但畫面上的數量以後端實際建立的 2 個為準。
    expect((await screen.findByRole("status")).textContent).toBe(
      "已建立 2 個同步工作，進度會顯示在同步工作清單。",
    );
  });

  test("asks for the range of a backfill and sends it as utc", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: CREATED });
    renderForm();
    await chooseBtcHourly(user);
    await user.click(screen.getByRole("radio", { name: "回補 backfill" }));

    await user.click(submitButton());
    expect(screen.getAllByRole("alert").map((alert) => alert.textContent)).toEqual([
      "回補需要開始時間。",
      "回補需要結束時間。",
    ]);
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("開始時間 (UTC)"), {
      target: { value: "2026-11-01T00:00" },
    });
    fireEvent.change(screen.getByLabelText("結束時間 (UTC)"), {
      target: { value: "2026-12-01T00:00" },
    });
    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      expect.objectContaining({
        mode: "backfill",
        start: "2026-11-01T00:00:00Z",
        end: "2026-12-01T00:00:00Z",
      }),
    ]);
  });

  test("hides the range and sends no start after switching back to incremental", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: CREATED });
    renderForm();
    await chooseBtcHourly(user);
    await user.click(screen.getByRole("radio", { name: "回補 backfill" }));
    fireEvent.change(screen.getByLabelText("開始時間 (UTC)"), {
      target: { value: "2026-11-01T00:00" },
    });

    await user.click(screen.getByRole("radio", { name: "增量 incremental" }));
    await user.click(submitButton());
    await screen.findByRole("status");

    expect(screen.queryByLabelText("開始時間 (UTC)")).toBeNull();
    const [body] = sentBodies(fetchMock);
    expect(body).not.toHaveProperty("start");
    expect(body).not.toHaveProperty("end");
  });

  test("turns off the timeframes when candles are not requested", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [MARKET_PATHS.sync]: CREATED });
    renderForm();
    await user.click(screen.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));
    await user.click(screen.getByRole("checkbox", { name: "K 線" }));
    await user.click(screen.getByRole("checkbox", { name: "合約規格" }));

    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "1H" }).disabled).toBe(true);
    expect(screen.getByText("只有 K 線需要時間框架。")).toBeTruthy();
    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      expect.objectContaining({ data_types: ["instrument"], timeframes: [] }),
    ]);
  });

  test("shows the error message and code from the envelope when the request is refused", async () => {
    const user = userEvent.setup();
    stubBackend({ [MARKET_PATHS.sync]: errorResponse(401, "UNAUTHORIZED", "缺少或錯誤的管理金鑰") });
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("同步請求失敗")).toBeTruthy();
    expect(within(alert).getByText("缺少或錯誤的管理金鑰")).toBeTruthy();
    expect(within(alert).getByText("UNAUTHORIZED · HTTP 401")).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("lists the reasons of a validation error", async () => {
    const user = userEvent.setup();
    const details = [{ loc: ["body"], msg: "Value error, start 不可以晚於現在", type: "value_error" }];
    stubBackend({
      [MARKET_PATHS.sync]: errorResponse(422, "VALIDATION_ERROR", "請求參數驗證失敗", details),
    });
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("請求參數驗證失敗")).toBeTruthy();
    expect(within(alert).getByRole("listitem").textContent).toBe("start 不可以晚於現在");
    expect(within(alert).getByText("VALIDATION_ERROR · HTTP 422")).toBeTruthy();
  });

  test("reports a dispatch failure without claiming that no job was created", async () => {
    const user = userEvent.setup();
    const message = "1 個同步工作無法派送到背景工作佇列（請確認 Redis 與 worker 狀態）";
    stubBackend({ [MARKET_PATHS.sync]: errorResponse(503, "DISPATCH_FAILED", message) });
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(message)).toBeTruthy();
    expect(within(alert).getByText("DISPATCH_FAILED · HTTP 503")).toBeTruthy();
    expect(alert.textContent).not.toContain("沒有建立");
  });

  test("replaces an earlier error with the success message on the next attempt", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      [MARKET_PATHS.sync]: errorResponse(503, "DISPATCH_FAILED", "無法派送"),
    };
    stubBackend(routes);
    renderForm();
    await chooseBtcHourly(user);
    await user.click(submitButton());
    await screen.findByRole("alert");

    routes[MARKET_PATHS.sync] = CREATED;
    await user.click(submitButton());

    expect(await screen.findByRole("status")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("cannot be sent twice while the request is on its way", async () => {
    const user = userEvent.setup();
    let respond: (response: Response) => void = () => undefined;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          respond = resolve;
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());

    expect(submitButton().textContent).toBe("送出中…");
    expect(submitButton().disabled).toBe(true);
    respond(Response.json(CREATED.body, { status: CREATED.status }));
    expect(await screen.findByRole("status")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  test("shows no symbol choices while the list is loading", () => {
    renderForm({ kind: "loading" });

    expect(within(screen.getByRole("group", { name: "標的" })).queryAllByRole("checkbox")).toEqual(
      [],
    );
  });

  test("says the symbols could not be loaded and lets the user retry", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    renderForm({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null }, onRetry);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText(/無法載入標的清單/).textContent).toBe(
      "無法載入標的清單 (BACKEND_UNREACHABLE)",
    );
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("says so when the backend has no symbols", () => {
    renderForm({ kind: "ready", data: [], refreshError: null });

    expect(screen.getByText("後端沒有任何標的。")).toBeTruthy();
  });

  test("adds the exchange to the labels when symbols come from more than one", () => {
    const onAnotherExchange: MarketSymbol = { ...MARKET_SYMBOLS[0], exchange: "binance" };
    renderForm({ kind: "ready", data: [MARKET_SYMBOLS[0], onAnotherExchange], refreshError: null });

    expect(screen.getByRole("checkbox", { name: "BTC-USDT-SWAP · binance" })).toBeTruthy();
  });
});
