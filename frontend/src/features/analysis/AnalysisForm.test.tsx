// @vitest-environment happy-dom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { ANALYSIS_PATHS, errorResponse, PENDING_RUN } from "@/test/analysisFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import type { AnalysisRun } from "@/types/analysis";
import type { MarketSymbol } from "@/types/market";

import { AnalysisForm } from "./AnalysisForm";

const READY: ResourceView<readonly MarketSymbol[]> = {
  kind: "ready",
  data: MARKET_SYMBOLS,
  refreshError: null,
};

const HOURLY_PENDING: AnalysisRun = {
  ...PENDING_RUN,
  id: "55555555-eeee-4eee-8eee-555555555555",
  timeframe: "1H",
};

const CREATED: StubResponse = successResponse([HOURLY_PENDING, PENDING_RUN], 202);

const CONFIG_LABEL = "進階設定（JSON，選填）";

function renderForm(view: ResourceView<readonly MarketSymbol[]> = READY, onRetrySymbols = vi.fn()) {
  renderWithProviders(<AnalysisForm onRetrySymbols={onRetrySymbols} symbolsView={view} />);
}

function sentBodies(fetchMock: ReturnType<typeof stubBackend>): unknown[] {
  return fetchMock.mock.calls
    .filter(([path]) => path === ANALYSIS_PATHS.run)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

async function chooseBtcHourly(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("radio", { name: "BTC-USDT-SWAP" }));
  await user.click(screen.getByRole("checkbox", { name: "1H" }));
}

function typeConfig(text: string) {
  fireEvent.change(screen.getByLabelText(CONFIG_LABEL), { target: { value: text } });
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name: /建立分析|送出中/ });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AnalysisForm", () => {
  test("offers the symbols the backend lists, one at a time, with nothing chosen", () => {
    renderForm();

    const symbols = within(screen.getByRole("group", { name: "標的" })).getAllByRole("radio");
    expect(symbols.map((radio) => radio.getAttribute("value"))).toEqual([
      "okx:BTC-USDT-SWAP",
      "okx:ETH-USDT-SWAP",
    ]);
    const timeframes = within(screen.getByRole("group", { name: "時間框架" }));
    expect(timeframes.getAllByRole<HTMLInputElement>("checkbox").some((box) => box.checked)).toBe(
      false,
    );
    expect(screen.getByLabelText<HTMLTextAreaElement>(CONFIG_LABEL).value).toBe("");
  });

  test("points out what is missing and sends nothing when the form is incomplete", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.run]: CREATED });
    renderForm();

    await user.click(submitButton());

    const alerts = screen.getAllByRole("alert").map((alert) => alert.textContent);
    expect(alerts).toEqual(["請選擇一個標的。", "請至少選擇一個時間框架。"]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("sends only the symbol and timeframes when the optional fields are left blank", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.run]: CREATED });
    renderForm();
    await chooseBtcHourly(user);
    await user.click(screen.getByRole("checkbox", { name: "4H" }));

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      { exchange: "okx", symbol: "BTC-USDT-SWAP", timeframes: ["1H", "4H"] },
    ]);
  });

  test("sends the range as utc and the advanced settings as a json object", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.run]: CREATED });
    renderForm();
    await chooseBtcHourly(user);
    fireEvent.change(screen.getByLabelText("開始時間 (UTC，選填)"), {
      target: { value: "2026-11-01T00:00" },
    });
    fireEvent.change(screen.getByLabelText("結束時間 (UTC，選填)"), {
      target: { value: "2026-12-01T00:00" },
    });
    typeConfig('{ "swing": { "external_left": 8 } }');

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        exchange: "okx",
        symbol: "BTC-USDT-SWAP",
        timeframes: ["1H"],
        start: "2026-11-01T00:00:00Z",
        end: "2026-12-01T00:00:00Z",
        config: { swing: { external_left: 8 } },
      },
    ]);
  });

  test.each([
    ["text that is not json", "{ swing: 8 }", /^進階設定不是合法的 JSON/],
    ["json that is not an object", "[1, 2]", /^進階設定必須是 JSON 物件/],
  ])("refuses advanced settings with %s and sends nothing", async (_label, text, message) => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [ANALYSIS_PATHS.run]: CREATED });
    renderForm();
    await chooseBtcHourly(user);
    typeConfig(text);

    await user.click(submitButton());

    expect(screen.getByRole("alert").textContent).toMatch(message);
    expect(screen.getByLabelText(CONFIG_LABEL).getAttribute("aria-invalid")).toBe("true");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("lists the runs the backend created, with their timeframe, status and id", async () => {
    const user = userEvent.setup();
    stubBackend({ [ANALYSIS_PATHS.run]: CREATED });
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());

    const status = await screen.findByRole("status");
    expect(status.textContent).toContain("已建立 2 個分析");
    expect(within(status).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "BTC-USDT-SWAP 1H · 等待中 · 55555555",
      "BTC-USDT-SWAP 4H · 等待中 · 11111111",
    ]);
  });

  test("shows the reason the backend gave when it refuses the request", async () => {
    const user = userEvent.setup();
    stubBackend({
      [ANALYSIS_PATHS.run]: errorResponse(
        422,
        "NO_CANDLES",
        "BTC-USDT-SWAP 1H 在指定範圍內沒有已收盤的 K 線",
      ),
    });
    renderForm();
    await chooseBtcHourly(user);

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("分析請求失敗");
    expect(alert.textContent).toContain("BTC-USDT-SWAP 1H 在指定範圍內沒有已收盤的 K 線");
    expect(alert.textContent).toContain("NO_CANDLES · HTTP 422");
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("names the parameter the backend rejected in the advanced settings", async () => {
    const user = userEvent.setup();
    stubBackend({
      [ANALYSIS_PATHS.run]: errorResponse(422, "VALIDATION_ERROR", "請求參數驗證失敗", [
        { loc: ["body", "config", "swing", "external_left"], msg: "Input should be greater than 0" },
      ]),
    });
    renderForm();
    await chooseBtcHourly(user);
    typeConfig('{ "swing": { "external_left": 0 } }');

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(
      "config.swing.external_left：Input should be greater than 0",
    );
  });

  test("says so instead of offering a made-up list when the symbols cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetrySymbols = vi.fn();
    renderForm({ kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null }, onRetrySymbols);

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(onRetrySymbols).toHaveBeenCalledOnce();
  });
});
