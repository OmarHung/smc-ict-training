// @vitest-environment happy-dom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { errorResponse } from "@/test/analysisFixtures";
import { DATASET_PATHS, PENDING_VERSION, SETUP_DEFINITIONS } from "@/test/datasetFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import type { SetupDefinition } from "@/types/dataset";
import type { MarketSymbol } from "@/types/market";

import { DatasetBuildForm } from "./DatasetBuildForm";

type View<T> = ResourceView<readonly T[]>;

const SYMBOLS: View<MarketSymbol> = { kind: "ready", data: MARKET_SYMBOLS, refreshError: null };
const DEFINITIONS: View<SetupDefinition> = {
  kind: "ready",
  data: SETUP_DEFINITIONS,
  refreshError: null,
};
const UNAVAILABLE = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

const CREATED: StubResponse = successResponse(PENDING_VERSION, 202);

type FormOptions = {
  symbols?: View<MarketSymbol>;
  definitions?: View<SetupDefinition>;
  onRetrySymbols?: () => void;
  onRetryDefinitions?: () => void;
};

function renderForm({
  symbols = SYMBOLS,
  definitions = DEFINITIONS,
  onRetrySymbols = vi.fn(),
  onRetryDefinitions = vi.fn(),
}: FormOptions = {}) {
  renderWithProviders(
    <DatasetBuildForm
      definitionsView={definitions}
      onRetryDefinitions={onRetryDefinitions}
      onRetrySymbols={onRetrySymbols}
      symbolsView={symbols}
    />,
  );
}

function sentBodies(fetchMock: ReturnType<typeof stubBackend>): unknown[] {
  return fetchMock.mock.calls
    .filter(([path]) => path === DATASET_PATHS.build)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

/** 填好可以送出的最小內容：名稱、BTC、一段範圍、一份定義。 */
async function fillMinimal(user: ReturnType<typeof userEvent.setup>) {
  type("名稱", "btc-eth-2026");
  await user.click(screen.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));
  type("開始時間 (UTC)", "2026-06-01T00:00");
  type("結束時間 (UTC)", "2026-12-26T00:00");
  await user.click(screen.getByRole("checkbox", { name: "order_block_retest_1h" }));
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name: /建立資料集|送出中/ });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DatasetBuildForm", () => {
  test("offers the symbols the backend lists, several at a time, with nothing chosen", () => {
    renderForm();

    const symbols = within(screen.getByRole("group", { name: "標的" })).getAllByRole<HTMLInputElement>(
      "checkbox",
    );
    expect(symbols.map((box) => [box.value, box.checked])).toEqual([
      ["okx:BTC-USDT-SWAP", false],
      ["okx:ETH-USDT-SWAP", false],
    ]);
    expect(screen.getByLabelText<HTMLInputElement>("名稱").value).toBe("");
  });

  test("offers the setup definitions the backend ships, each with its timeframe and description", () => {
    renderForm();

    const boxes = within(screen.getByRole("group", { name: "Setup 定義" })).getAllByRole<HTMLInputElement>(
      "checkbox",
    );
    const described = boxes.map((box) => {
      const description = document.getElementById(box.getAttribute("aria-describedby") ?? "");
      return [box.value, box.checked, box.closest("label")?.textContent, description?.textContent];
    });
    expect(described).toEqual([
      [
        "order_block_retest_1h",
        false,
        "order_block_retest_1h1H趨勢方向上回測尚未被觸及的 Order Block",
        "趨勢方向上回測尚未被觸及的 Order Block",
      ],
      [
        "sweep_mss_fvg_15m",
        false,
        "sweep_mss_fvg_15m15m流動性被掃之後出現 MSS，回到 FVG 進場",
        "流動性被掃之後出現 MSS，回到 FVG 進場",
      ],
    ]);
  });

  test("keeps the advanced settings the user opened open after a mistake in them is corrected", async () => {
    const user = userEvent.setup();
    stubBackend({ [DATASET_PATHS.build]: CREATED });
    renderForm();
    await fillMinimal(user);
    const advanced = screen.getByText("進階設定（選填）").closest("details");
    await user.click(screen.getByText("進階設定（選填）"));
    type("暖機天數 warmup_days", "731");
    await user.click(submitButton());
    expect(screen.getByRole("alert")).toBeTruthy();

    type("暖機天數 warmup_days", "30");

    expect(screen.queryByRole("alert")).toBeNull();
    expect(advanced?.open).toBe(true);
  });

  test("keeps the advanced settings folded away and empty", () => {
    renderForm();

    const advanced = screen.getByText("進階設定（選填）").closest("details");
    expect(advanced?.open).toBe(false);
    const labels = [
      "暖機天數 warmup_days",
      "最長持有 K 線數 label.max_holding_bars",
      "切分間隔（小時）split.embargo_hours",
      "Walk-forward 折數 split.walk_forward_folds",
    ];
    expect(labels.map((label) => screen.getByLabelText<HTMLInputElement>(label).value)).toEqual([
      "",
      "",
      "",
      "",
    ]);
  });

  test("points out what is missing and sends nothing when the form is incomplete", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [DATASET_PATHS.build]: CREATED });
    renderForm();

    await user.click(submitButton());

    expect(screen.getAllByRole("alert").map((alert) => alert.textContent)).toEqual([
      "請輸入資料集名稱。",
      "請至少選擇一個標的。",
      "請輸入開始時間。",
      "請輸入結束時間。",
      "請至少選擇一份 Setup 定義。",
    ]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("sends only what was filled in, leaving every other setting to the backend", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [DATASET_PATHS.build]: CREATED });
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        name: "btc-eth-2026",
        recipe: {
          exchange: "okx",
          symbols: ["BTC-USDT-SWAP"],
          start: "2026-06-01T00:00:00Z",
          end: "2026-12-26T00:00:00Z",
          definitions: ["order_block_retest_1h"],
        },
      },
    ]);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
  });

  test("sends the description, every chosen symbol and definition, and the advanced settings as numbers", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [DATASET_PATHS.build]: CREATED });
    renderForm();
    await fillMinimal(user);
    type("說明（選填）", "BTC 與 ETH 的 Order Block");
    await user.click(screen.getByRole("checkbox", { name: "ETH-USDT-SWAP" }));
    await user.click(screen.getByRole("checkbox", { name: "sweep_mss_fvg_15m" }));
    type("暖機天數 warmup_days", "120");
    type("最長持有 K 線數 label.max_holding_bars", "48");
    type("切分間隔（小時）split.embargo_hours", "12.5");
    type("Walk-forward 折數 split.walk_forward_folds", "5");

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        name: "btc-eth-2026",
        description: "BTC 與 ETH 的 Order Block",
        recipe: {
          exchange: "okx",
          symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
          start: "2026-06-01T00:00:00Z",
          end: "2026-12-26T00:00:00Z",
          definitions: ["order_block_retest_1h", "sweep_mss_fvg_15m"],
          warmup_days: 120,
          label: { max_holding_bars: 48 },
          split: { embargo_hours: 12.5, walk_forward_folds: 5 },
        },
      },
    ]);
  });

  test("refuses an advanced setting outside the backend's range, opens the section and sends nothing", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({ [DATASET_PATHS.build]: CREATED });
    renderForm();
    await fillMinimal(user);
    type("暖機天數 warmup_days", "731");

    await user.click(submitButton());

    const field = screen.getByLabelText("暖機天數 warmup_days");
    expect(screen.getByRole("alert").textContent).toBe(
      "請輸入 0 到 730 之間的整數，或留白使用預設值。",
    );
    expect(field.getAttribute("aria-invalid")).toBe("true");
    expect(field.closest("details")?.open).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("says which version the backend created and where to follow its progress", async () => {
    const user = userEvent.setup();
    stubBackend({ [DATASET_PATHS.build]: CREATED });
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("status")).textContent).toBe(
      "已建立 btc-eth-2026 v3（等待中 · 11111111），進度會顯示在版本清單。",
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test.each([
    [422, "NO_CANDLES", "BTC-USDT-SWAP 1H 在指定範圍內沒有已收盤的 K 線"],
    [404, "NOT_FOUND", "找不到標的 BTC-USDT-SWAP（交易所 okx）"],
    [503, "DISPATCH_FAILED", "無法派送到背景工作佇列"],
  ])("shows the reason the backend gave when it answers %d %s", async (status, code, message) => {
    const user = userEvent.setup();
    stubBackend({ [DATASET_PATHS.build]: errorResponse(status, code, message) });
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("建立資料集的請求失敗");
    expect(alert.textContent).toContain(message);
    expect(alert.textContent).toContain(`${code} · HTTP ${status}`);
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("names the recipe field the backend rejected", async () => {
    const user = userEvent.setup();
    stubBackend({
      [DATASET_PATHS.build]: errorResponse(422, "VALIDATION_ERROR", "請求參數驗證失敗", [
        { loc: ["body", "recipe", "split"], msg: "embargo_hours 必須介於 0 與 720" },
      ]),
    });
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toContain(
      "recipe.split：embargo_hours 必須介於 0 與 720",
    );
  });

  test("says so instead of offering a made-up list when the definitions cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetryDefinitions = vi.fn();
    renderForm({ definitions: UNAVAILABLE, onRetryDefinitions });

    await user.click(screen.getByRole("button", { name: "重試" }));

    const group = within(screen.getByRole("group", { name: "Setup 定義" }));
    expect(group.getByRole("status").textContent).toBe(
      "無法載入 Setup 定義 (BACKEND_UNREACHABLE)",
    );
    expect(group.queryAllByRole("checkbox")).toHaveLength(0);
    expect(onRetryDefinitions).toHaveBeenCalledOnce();
  });

  test("says so when the backend ships no setup definition", () => {
    renderForm({ definitions: { kind: "ready", data: [], refreshError: null } });

    expect(screen.getByText("後端沒有任何 Setup 定義。")).toBeTruthy();
  });

  test("shows placeholders, not choices, while the definitions are loading", () => {
    renderForm({ definitions: { kind: "loading" } });

    const group = within(screen.getByRole("group", { name: "Setup 定義" }));
    expect(group.queryAllByRole("checkbox")).toHaveLength(0);
  });

  test("lets the user retry when the symbols cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetrySymbols = vi.fn();
    renderForm({ symbols: UNAVAILABLE, onRetrySymbols });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(within(screen.getByRole("group", { name: "標的" })).queryAllByRole("checkbox")).toHaveLength(0);
    expect(onRetrySymbols).toHaveBeenCalledOnce();
  });
});
