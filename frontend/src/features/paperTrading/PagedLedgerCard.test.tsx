// @vitest-environment happy-dom
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { usePaperOrders, type PaperPollInterval } from "@/hooks/usePaperTrading";
import {
  FIRST_PAGE,
  pageResponse,
  paperLedgerPath,
  RAW_ORDERS,
  RUNNING_ID,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  type StubResponse,
} from "@/test/stubBackend";

import { LEDGER_PAGE_SIZE, PagedLedgerCard } from "./PagedLedgerCard";

const FIRST = paperLedgerPath("orders", RUNNING_ID, FIRST_PAGE);
const SECOND = paperLedgerPath("orders", RUNNING_ID, "limit=25&offset=25");
const POLL_MS = 30_000;
const TOTAL = 60;

const FIRST_RESPONSE = pageResponse(RAW_ORDERS, { total: TOTAL, limit: 25, offset: 0 });
const SECOND_RESPONSE = pageResponse(RAW_ORDERS.slice(0, 1), { total: TOTAL, limit: 25, offset: 25 });

/** 用進場單當作內容的最小清單：每一列只顯示 Setup 編號。 */
function Ledger({ pollInterval = false }: { pollInterval?: PaperPollInterval }) {
  const [offset, setOffset] = useState(0);
  const query = usePaperOrders(RUNNING_ID, { limit: LEDGER_PAGE_SIZE, offset }, pollInterval);

  return (
    <PagedLedgerCard
      errorTitle="無法取得清單"
      header={<p>清單上方的說明</p>}
      offset={offset}
      onPageChange={setOffset}
      query={query}
      title="清單 Ledger"
    >
      {(rows) =>
        rows === null ? (
          <p>佔位</p>
        ) : (
          <ul>
            {rows.map((row) => (
              <li key={row.setup_id}>{row.setup_id}</li>
            ))}
          </ul>
        )
      }
    </PagedLedgerCard>
  );
}

function card(): HTMLElement {
  return screen.getByRole("region", { name: "清單 Ledger" });
}

function rows(): (string | null)[] {
  return screen.queryAllByRole("listitem").map((item) => item.textContent);
}

function pageButton(name: "上一頁" | "下一頁"): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PagedLedgerCard", () => {
  test("shows a page of 25 rows at a time", () => {
    expect(LEDGER_PAGE_SIZE).toBe(25);
  });

  test("lets the table draw its placeholder, with no page count, while loading", () => {
    stubBackend({ [FIRST]: FIRST_RESPONSE });

    renderWithProviders(<Ledger />);

    expect(card().getAttribute("aria-busy")).toBe("true");
    expect(screen.getByText("佔位")).toBeTruthy();
    expect(screen.getByText("清單上方的說明")).toBeTruthy();
    expect(screen.queryByText(/共 .* 筆/)).toBeNull();
  });

  test("shows the rows and where they are in the whole list", async () => {
    stubBackend({ [FIRST]: FIRST_RESPONSE });

    renderWithProviders(<Ledger />);

    expect(await screen.findByText("第 1–3 筆，共 60 筆")).toBeTruthy();
    expect(rows()).toEqual(RAW_ORDERS.map((order) => order.setup_id));
    expect(card().getAttribute("aria-busy")).toBe("false");
    expect(pageButton("上一頁").disabled).toBe(true);
    expect(pageButton("下一頁").disabled).toBe(false);
  });

  test("keeps showing the current page until the next one arrives", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [FIRST]: FIRST_RESPONSE, [SECOND]: SECOND_RESPONSE });
    renderWithProviders(<Ledger />);
    await screen.findByText("第 1–3 筆，共 60 筆");

    await user.click(pageButton("下一頁"));

    expect(await screen.findByText("第 26–26 筆，共 60 筆")).toBeTruthy();
    expect(rows()).toEqual([RAW_ORDERS[0]!.setup_id]);
    expect(countRequests(fetchMock, SECOND)).toBe(1);
    expect(pageButton("上一頁").disabled).toBe(false);
  });

  test("goes back to the previous page", async () => {
    const user = userEvent.setup();
    stubBackend({ [FIRST]: FIRST_RESPONSE, [SECOND]: SECOND_RESPONSE });
    renderWithProviders(<Ledger />);
    await screen.findByText("第 1–3 筆，共 60 筆");
    await user.click(pageButton("下一頁"));
    await screen.findByText("第 26–26 筆，共 60 筆");

    await user.click(pageButton("上一頁"));

    expect(await screen.findByText("第 1–3 筆，共 60 筆")).toBeTruthy();
    expect(rows()).toHaveLength(RAW_ORDERS.length);
  });

  test("marks the card as busy and locks paging while another page is on its way", async () => {
    const user = userEvent.setup();
    let release: (response: Response) => void = () => {};
    const routes: Record<string, StubResponse> = { [FIRST]: FIRST_RESPONSE };
    const fetchMock = stubBackend(routes);
    fetchMock.mockImplementation(async (input) => {
      if (input === SECOND) {
        return new Promise<Response>((resolve) => {
          release = resolve;
        });
      }
      return Response.json(FIRST_RESPONSE.body, { status: 200 });
    });
    renderWithProviders(<Ledger />);
    await screen.findByText("第 1–3 筆，共 60 筆");

    await user.click(pageButton("下一頁"));

    await waitFor(() => expect(card().getAttribute("aria-busy")).toBe("true"));
    expect(rows()).toHaveLength(RAW_ORDERS.length);
    expect(pageButton("上一頁").disabled).toBe(true);
    expect(pageButton("下一頁").disabled).toBe(true);

    release(Response.json(SECOND_RESPONSE.body, { status: 200 }));
    expect(await screen.findByText("第 26–26 筆，共 60 筆")).toBeTruthy();
    expect(card().getAttribute("aria-busy")).toBe("false");
  });

  test("shows the error and retries when the list cannot be loaded", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = { [FIRST]: BACKEND_UNREACHABLE_RESPONSE };
    stubBackend(routes);
    renderWithProviders(<Ledger />);
    expect(await screen.findByText("無法取得清單")).toBeTruthy();
    expect(screen.getByText("BACKEND_UNREACHABLE · HTTP 502")).toBeTruthy();
    expect(screen.getByText("清單上方的說明")).toBeTruthy();

    routes[FIRST] = FIRST_RESPONSE;
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("第 1–3 筆，共 60 筆")).toBeTruthy();
    expect(screen.queryByText("無法取得清單")).toBeNull();
  });

  test("keeps the way back, next to the error, when another page cannot be loaded", async () => {
    const user = userEvent.setup();
    stubBackend({ [FIRST]: FIRST_RESPONSE, [SECOND]: BACKEND_UNREACHABLE_RESPONSE });
    renderWithProviders(<Ledger />);
    await screen.findByText("第 1–3 筆，共 60 筆");

    await user.click(pageButton("下一頁"));

    expect(await screen.findByText("無法取得清單")).toBeTruthy();
    expect(screen.getByRole("button", { name: "重試" })).toBeTruthy();
    expect(pageButton("上一頁").disabled).toBe(false);
    expect(pageButton("下一頁").disabled).toBe(true);
    expect(screen.getByText("這一頁沒有取得，不知道後面還有沒有資料。")).toBeTruthy();
  });

  test("goes back to the page it had after another page failed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [FIRST]: FIRST_RESPONSE, [SECOND]: BACKEND_UNREACHABLE_RESPONSE });
    renderWithProviders(<Ledger />);
    await screen.findByText("第 1–3 筆，共 60 筆");
    await user.click(pageButton("下一頁"));
    await screen.findByText("無法取得清單");

    await user.click(pageButton("上一頁"));

    expect(await screen.findByText("第 1–3 筆，共 60 筆")).toBeTruthy();
    expect(rows()).toHaveLength(RAW_ORDERS.length);
    expect(screen.queryByText("無法取得清單")).toBeNull();
    expect(countRequests(fetchMock, SECOND)).toBe(1);
  });

  test("loads the failed page once it can be reached again", async () => {
    const user = userEvent.setup();
    const routes: Record<string, StubResponse> = {
      [FIRST]: FIRST_RESPONSE,
      [SECOND]: BACKEND_UNREACHABLE_RESPONSE,
    };
    stubBackend(routes);
    renderWithProviders(<Ledger />);
    await screen.findByText("第 1–3 筆，共 60 筆");
    await user.click(pageButton("下一頁"));
    await screen.findByText("無法取得清單");

    routes[SECOND] = SECOND_RESPONSE;
    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(await screen.findByText("第 26–26 筆，共 60 筆")).toBeTruthy();
    expect(pageButton("上一頁").disabled).toBe(false);
  });

  test("offers no paging when the very first page cannot be loaded", async () => {
    stubBackend({ [FIRST]: BACKEND_UNREACHABLE_RESPONSE });

    renderWithProviders(<Ledger />);

    expect(await screen.findByText("無法取得清單")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "上一頁" })).toBeNull();
    expect(screen.queryByRole("button", { name: "下一頁" })).toBeNull();
  });

  test("keeps the rows it has and says they were not updated when a refresh fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, StubResponse> = { [FIRST]: FIRST_RESPONSE };
    stubBackend(routes);
    renderWithProviders(<Ledger pollInterval={POLL_MS} />);
    await screen.findByText("第 1–3 筆，共 60 筆");

    routes[FIRST] = BACKEND_UNREACHABLE_RESPONSE;
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));

    expect((await screen.findByText(/無法更新，顯示的是先前取得的資料/)).textContent).toBe(
      "無法更新，顯示的是先前取得的資料 (BACKEND_UNREACHABLE)",
    );
    expect(rows()).toHaveLength(RAW_ORDERS.length);
    expect(screen.getByText("第 1–3 筆，共 60 筆")).toBeTruthy();
  });
});
