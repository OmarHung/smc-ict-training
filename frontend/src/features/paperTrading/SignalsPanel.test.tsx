// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  FIRST_PAGE,
  pageResponse,
  PAPER_NOT_FOUND_RESPONSE,
  paperLedgerPath,
  RAW_REJECT_SIGNAL,
  RAW_SIGNAL_DETAIL,
  RAW_SIGNALS,
  RAW_WAIT_SIGNAL,
  RAW_WAIT_SIGNAL_DETAIL,
  RUNNING_ID,
  SIGNALS_META,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { SignalsPanel } from "./SignalsPanel";

const PATH = paperLedgerPath("signals", RUNNING_ID, FIRST_PAGE);
const REJECT_PATH = paperLedgerPath("signals", RUNNING_ID, `action=reject&${FIRST_PAGE}`);
const SELL_PATH = paperLedgerPath("signals", RUNNING_ID, `action=sell&${FIRST_PAGE}`);
const SECOND_PAGE = paperLedgerPath("signals", RUNNING_ID, "limit=25&offset=25");
const WAIT_DETAIL_PATH = paperLedgerPath(`signals/${RAW_WAIT_SIGNAL.setup_id}`);
const BUY_DETAIL_PATH = paperLedgerPath(`signals/${RAW_SIGNAL_DETAIL.setup_id}`);
const PAGE_TEXT = "第 1–3 筆，共 3 筆";
const WAIT_ROW = `訊號 ${RAW_WAIT_SIGNAL.setup_id}`;

function renderPanel(routes: Record<string, StubResponse> = {}) {
  const fetchMock = stubBackend({
    [PATH]: pageResponse(RAW_SIGNALS, SIGNALS_META),
    [WAIT_DETAIL_PATH]: successResponse(RAW_WAIT_SIGNAL_DETAIL),
    [BUY_DETAIL_PATH]: successResponse(RAW_SIGNAL_DETAIL),
    ...routes,
  });
  renderWithProviders(<SignalsPanel pollInterval={false} sessionId={RUNNING_ID} />);
  return fetchMock;
}

function table(): HTMLElement {
  return screen.getByRole("group", { name: "訊號" });
}

/** 主列（有「展開 / 收合」按鈕的列）。 */
function rows(): (string | null)[][] {
  return within(table())
    .getAllByRole("row")
    .filter((row) => within(row).queryByRole("button", { name: /^(展開|收合) 訊號/ }) !== null)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

function filter(): HTMLSelectElement {
  return screen.getByLabelText<HTMLSelectElement>("決定");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SignalsPanel", () => {
  test("asks for the first page of every signal of this account", () => {
    const fetchMock = renderPanel();

    expect(countRequests(fetchMock, PATH)).toBe(1);
    expect(screen.getByRole("region", { name: "訊號 Signals" }).getAttribute("aria-busy")).toBe(
      "true",
    );
    expect(filter().value).toBe("");
  });

  test("lists every setup with what was decided and why, including the ones not taken", async () => {
    renderPanel();
    await screen.findByText(PAGE_TEXT);

    expect(
      within(table())
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual([
      "成立時間",
      "標的",
      "定義",
      "方向",
      "決定與原因",
      "進場價",
      "停損",
      "停利",
      "模型分數",
      "門檻",
      "明細",
    ]);
    expect(rows()).toEqual([
      [
        "2026-12-26 03:10 UTC",
        "BTC-USDT-SWAP5m",
        "silver_bullet_5m",
        "做空 Short",
        "等待 Wait：風險限制：同時持有的部位達到上限",
        "3,287.51",
        "3,274.52",
        "3,313.48",
        "—",
        "—",
        "展開",
      ],
      [
        "2026-12-26 02:20 UTC",
        "BTC-USDT-SWAP5m",
        "silver_bullet_5m",
        "做空 Short",
        "拒絕 Reject：模型分數沒有達到門檻",
        "3,287.51",
        "3,274.52",
        "3,313.48",
        "0.4312",
        "0.5500",
        "展開",
      ],
      [
        "2026-01-15 19:15 UTC",
        "ETH-USDT-SWAP5m",
        "silver_bullet_5m",
        "做多 Long",
        "買進 Buy",
        "3,287.51",
        "3,274.52",
        "3,313.48",
        "—",
        "—",
        "展開",
      ],
    ]);
  });

  test("explains what waiting and rejecting mean", () => {
    renderPanel();

    expect(
      screen.getByText(
        "每一個 Setup 的決定都列在這裡，沒有進場的也在；「等待」是帳戶狀態（風險限制）不允許，「拒絕」是某一項檢查沒過。",
      ),
    ).toBeTruthy();
  });

  test("offers every kind of decision as a filter", () => {
    renderPanel();

    expect(within(filter()).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "全部",
      "買進 Buy",
      "賣出 Sell",
      "等待 Wait",
      "拒絕 Reject",
    ]);
  });

  test("asks the backend for one kind of decision when filtered", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel({
      [REJECT_PATH]: pageResponse([RAW_REJECT_SIGNAL], { total: 1, limit: 25, offset: 0 }),
    });
    await screen.findByText(PAGE_TEXT);

    await user.selectOptions(filter(), "reject");

    expect(await screen.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(rows().map((cells) => cells[4])).toEqual(["拒絕 Reject：模型分數沒有達到門檻"]);
    expect(countRequests(fetchMock, REJECT_PATH)).toBe(1);
  });

  test("says nothing matches the filter instead of saying the account has no signals", async () => {
    const user = userEvent.setup();
    renderPanel({ [SELL_PATH]: pageResponse([], { total: 0, limit: 25, offset: 0 }) });
    await screen.findByText(PAGE_TEXT);

    await user.selectOptions(filter(), "sell");

    expect(await screen.findByText("沒有符合篩選條件的訊號。")).toBeTruthy();
    expect(screen.queryByText("這個帳戶還沒有任何訊號。")).toBeNull();
  });

  test("goes back to every signal when the filter is cleared", async () => {
    const user = userEvent.setup();
    renderPanel({ [SELL_PATH]: pageResponse([], { total: 0, limit: 25, offset: 0 }) });
    await screen.findByText(PAGE_TEXT);
    await user.selectOptions(filter(), "sell");
    await screen.findByText("沒有符合篩選條件的訊號。");

    await user.selectOptions(filter(), "");

    expect(await screen.findByText(PAGE_TEXT)).toBeTruthy();
    expect(rows()).toHaveLength(3);
  });

  test("returns to the first page and closes open rows when the filter changes", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel({
      [PATH]: pageResponse(RAW_SIGNALS, { total: 60, limit: 25, offset: 0 }),
      [SECOND_PAGE]: pageResponse([RAW_WAIT_SIGNAL], { total: 60, limit: 25, offset: 25 }),
      [REJECT_PATH]: pageResponse([RAW_WAIT_SIGNAL], { total: 1, limit: 25, offset: 0 }),
    });
    await screen.findByText("第 1–3 筆，共 60 筆");
    await user.click(screen.getByRole("button", { name: "下一頁" }));
    await screen.findByText("第 26–26 筆，共 60 筆");
    await user.click(screen.getByRole("button", { name: `展開 ${WAIT_ROW}` }));
    await screen.findByRole("heading", { name: "決策 Decision" });

    await user.selectOptions(filter(), "reject");

    expect(await screen.findByText("第 1–1 筆，共 1 筆")).toBeTruthy();
    expect(countRequests(fetchMock, REJECT_PATH)).toBe(1);
    expect(screen.queryByRole("heading", { name: "決策 Decision" })).toBeNull();
    expect(screen.getByRole("button", { name: `展開 ${WAIT_ROW}` })).toBeTruthy();
  });

  test("opens a signal that was not taken to show which check stopped it", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel();
    await screen.findByText(PAGE_TEXT);

    await user.click(screen.getByRole("button", { name: `展開 ${WAIT_ROW}` }));

    expect(await screen.findByRole("heading", { name: "風險限制的檢查 Risk checks" })).toBeTruthy();
    expect(
      within(screen.getByRole("list", { name: "風險限制的檢查" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["沒過同時持有的部位上限account持有 3 個部位，上限 3"]);
    expect(countRequests(fetchMock, WAIT_DETAIL_PATH)).toBe(1);
    const button = screen.getByRole("button", { name: `收合 ${WAIT_ROW}` });
    expect(document.getElementById(button.getAttribute("aria-controls") ?? "")).not.toBeNull();
  });

  test("says it is loading the checks before they arrive", async () => {
    const user = userEvent.setup();
    const fetchMock = renderPanel();
    await screen.findByText(PAGE_TEXT);
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));

    await user.click(screen.getByRole("button", { name: `展開 ${WAIT_ROW}` }));

    expect((await screen.findByRole("status")).textContent).toBe("正在讀取這個訊號的檢查與 Setup…");
  });

  test("closes the signal again", async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText(PAGE_TEXT);
    await user.click(screen.getByRole("button", { name: `展開 ${WAIT_ROW}` }));
    await screen.findByRole("heading", { name: "決策 Decision" });

    await user.click(screen.getByRole("button", { name: `收合 ${WAIT_ROW}` }));

    expect(screen.queryByRole("heading", { name: "決策 Decision" })).toBeNull();
  });

  test("shows the error for that signal only and retries it", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { [WAIT_DETAIL_PATH]: PAPER_NOT_FOUND_RESPONSE };
    const fetchMock = renderPanel(routes);
    await screen.findByText(PAGE_TEXT);
    await user.click(screen.getByRole("button", { name: `展開 ${WAIT_ROW}` }));
    expect(await screen.findByText("無法取得這個訊號的檢查與 Setup")).toBeTruthy();
    expect(rows()).toHaveLength(3);

    fetchMock.mockImplementation(async () =>
      Response.json(successResponse(RAW_WAIT_SIGNAL_DETAIL).body, { status: 200 }),
    );
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByRole("heading", { name: "決策 Decision" })).toBeTruthy();
    await waitFor(() =>
      expect(screen.queryByText("無法取得這個訊號的檢查與 Setup")).toBeNull(),
    );
  });

  test("says the account has no signals yet when there are none", async () => {
    renderPanel({ [PATH]: pageResponse([], { total: 0, limit: 25, offset: 0 }) });

    expect(await screen.findByText("這個帳戶還沒有任何訊號。")).toBeTruthy();
  });

  test("lets the user leave a filter whose signals could not be loaded", async () => {
    const user = userEvent.setup();
    renderPanel({ [REJECT_PATH]: BACKEND_UNREACHABLE_RESPONSE });
    await screen.findByText(PAGE_TEXT);
    await user.selectOptions(filter(), "reject");
    expect(await screen.findByText("無法取得訊號")).toBeTruthy();
    expect(screen.getByRole("button", { name: "重試" })).toBeTruthy();

    await user.selectOptions(filter(), "");

    expect(await screen.findByText(PAGE_TEXT)).toBeTruthy();
    expect(screen.queryByText("無法取得訊號")).toBeNull();
    expect(rows()).toHaveLength(3);
  });

  test("keeps the way back to the previous page when the next page of signals fails", async () => {
    const user = userEvent.setup();
    renderPanel({
      [PATH]: pageResponse(RAW_SIGNALS, { total: 60, limit: 25, offset: 0 }),
      [SECOND_PAGE]: BACKEND_UNREACHABLE_RESPONSE,
    });
    await screen.findByText("第 1–3 筆，共 60 筆");
    await user.click(screen.getByRole("button", { name: "下一頁" }));
    expect(await screen.findByText("無法取得訊號")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "上一頁" }));

    expect(await screen.findByText("第 1–3 筆，共 60 筆")).toBeTruthy();
    expect(rows()).toHaveLength(3);
  });

  test("shows the error and keeps the filter when the signals cannot be loaded", async () => {
    renderPanel({ [PATH]: BACKEND_UNREACHABLE_RESPONSE });

    expect(await screen.findByText("無法取得訊號")).toBeTruthy();
    expect(filter()).toBeTruthy();
    expect(screen.queryByRole("group", { name: "訊號" })).toBeNull();
  });
});
