// @vitest-environment happy-dom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import {
  BACKTEST_OPTIONS,
  BACKTEST_PATHS,
  MODEL_NOT_FOUND_RESPONSE,
  MODEL_NOT_USABLE_RESPONSE,
  PENDING_JOB,
  RAW_OPTIONS,
  SYMBOL_NOT_FOUND_RESPONSE,
  TOO_MANY_ACTIVE_RESPONSE,
  ZERO_FEE_RESPONSE,
} from "@/test/backtestFixtures";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { MARKET_SYMBOLS } from "@/test/marketFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";
import {
  CLASSIFICATION_MODEL_ID,
  MODELS,
  REGRESSION_MODEL_ID,
} from "@/test/trainingFixtures";
import { backtestOptionsSchema, type BacktestOptions } from "@/types/backtest";
import type { MarketSymbol } from "@/types/market";
import type { Model } from "@/types/training";

import { BacktestForm } from "./BacktestForm";

vi.mock("next/link", () => import("@/test/LinkStub"));

type View<T> = ResourceView<readonly T[]>;

const OPTIONS: ResourceView<BacktestOptions> = {
  kind: "ready",
  data: BACKTEST_OPTIONS,
  refreshError: null,
};
const SYMBOLS: View<MarketSymbol> = { kind: "ready", data: MARKET_SYMBOLS, refreshError: null };
const MODELS_VIEW: View<Model> = { kind: "ready", data: MODELS, refreshError: null };
const UNAVAILABLE = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

const TAKER_FEE = "吃單手續費 % taker_fee_pct";
const SLIPPAGE = "滑價 % slippage_pct";
const SPREAD = "點差 % spread_pct";
const MAX_DRAWDOWN = "最大回撤 % max_drawdown_pct";
const ADVANCED = "進階設定：風險限制";

/** 預設值都沒有改、只填了必填內容時送出的 body。 */
const MINIMAL_BODY = {
  name: "rule-2026",
  spec: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
    start: "2026-01-01T00:00:00Z",
    end: "2026-06-01T00:00:00Z",
    definitions: ["order_block_retest_1h"],
    execution: {
      timeframe: "5m",
      entry_order: "limit",
      maker_fee_pct: 0.02,
      taker_fee_pct: 0.05,
      slippage_pct: 0.02,
      spread_pct: 0.01,
    },
    account: {
      initial_equity: 10000,
      leverage: 3,
      sizing: { method: "fixed_fractional", risk_pct: 1 },
    },
    risk: {
      max_leverage: 5,
      max_daily_loss_pct: 3,
      max_drawdown_pct: 20,
      max_open_positions: 3,
      max_total_exposure_pct: 300,
      max_consecutive_losses: 4,
    },
  },
};

type FormOptions = {
  options?: ResourceView<BacktestOptions>;
  symbols?: View<MarketSymbol>;
  models?: View<Model>;
  onRetryOptions?: () => void;
  onRetrySymbols?: () => void;
  onRetryModels?: () => void;
};

function renderForm({
  options = OPTIONS,
  symbols = SYMBOLS,
  models = MODELS_VIEW,
  onRetryOptions = vi.fn(),
  onRetrySymbols = vi.fn(),
  onRetryModels = vi.fn(),
}: FormOptions = {}) {
  renderWithProviders(
    <BacktestForm
      modelsView={models}
      onRetryModels={onRetryModels}
      onRetryOptions={onRetryOptions}
      onRetrySymbols={onRetrySymbols}
      optionsView={options}
      symbolsView={symbols}
    />,
  );
}

function readyOptions(data: BacktestOptions): ResourceView<BacktestOptions> {
  return { kind: "ready", data, refreshError: null };
}

function stubCreate(response: StubResponse = successResponse(PENDING_JOB, 202)) {
  return stubBackend({ [BACKTEST_PATHS.backtests]: response });
}

type SentBody = typeof MINIMAL_BODY & { spec: { ai_filters?: unknown } };

function sentBodies(fetchMock: ReturnType<typeof stubBackend>): SentBody[] {
  return fetchMock.mock.calls
    .filter(([path]) => path === BACKTEST_PATHS.backtests)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function valueOf(label: string): string {
  return screen.getByLabelText<HTMLInputElement>(label).value;
}

type User = ReturnType<typeof userEvent.setup>;

/** 填好可以送出的最小內容：名稱、一份 1H 的定義、BTC、一段範圍。 */
async function fillMinimal(user: User) {
  type("回測名稱", "rule-2026");
  await user.click(screen.getByRole("checkbox", { name: "order_block_retest_1h（1H）" }));
  await user.click(screen.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));
  type("開始時間 (UTC)", "2026-01-01T00:00");
  type("結束時間 (UTC)", "2026-06-01T00:00");
}

/** 新增一列 AI 過濾，選模型、填門檻。 */
async function addFilter(user: User, position: number, modelId: string, threshold: string) {
  await user.click(screen.getByRole("button", { name: "新增 AI 過濾" }));
  await user.selectOptions(screen.getByLabelText(`AI 過濾 ${position} 的模型`), modelId);
  type(`AI 過濾 ${position} 的門檻`, threshold);
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name: /開始回測|送出中/ });
}

function alerts(): (string | null)[] {
  return screen.queryAllByRole("alert").map((alert) => alert.textContent);
}

function checkedRadio(legend: string): string | null | undefined {
  return within(screen.getByRole("group", { name: legend }))
    .getAllByRole<HTMLInputElement>("radio")
    .find((radio) => radio.checked)
    ?.closest("label")?.textContent;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BacktestForm", () => {
  test("shows no form and no defaults while the options are loading", () => {
    renderForm({ options: { kind: "loading" } });

    expect(screen.getByRole("status").textContent).toBe("正在讀取回測的選項與預設值…");
    expect(screen.queryByRole("button", { name: "開始回測" })).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  test("says the options could not be loaded and offers a retry instead of a form", async () => {
    const user = userEvent.setup();
    const onRetryOptions = vi.fn();
    renderForm({ options: UNAVAILABLE, onRetryOptions });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得回測的選項")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "開始回測" })).toBeNull();
    expect(onRetryOptions).toHaveBeenCalledOnce();
  });

  test("starts with nothing chosen and every setting at the backend default", () => {
    renderForm();

    expect(screen.getByText("建立回測 New Backtest")).toBeTruthy();
    expect(valueOf("回測名稱")).toBe("");
    expect(screen.getAllByRole<HTMLInputElement>("checkbox").some((box) => box.checked)).toBe(false);
    expect(checkedRadio("撮合時間框架 execution.timeframe")).toBe("5m");
    expect(checkedRadio("進場方式 execution.entry_order")).toBe("限價單 Limit");
    const numbers = [
      "掛單手續費 % maker_fee_pct",
      TAKER_FEE,
      SLIPPAGE,
      SPREAD,
      "起始資金 initial_equity",
      "槓桿 leverage",
      "每筆風險 % risk_pct",
      "最大槓桿 max_leverage",
      "單日最大虧損 % max_daily_loss_pct",
      MAX_DRAWDOWN,
      "最多同時持有部位數 max_open_positions",
      "總曝險上限 % max_total_exposure_pct",
      "最多連續虧損筆數 max_consecutive_losses",
    ].map(valueOf);
    expect(numbers).toEqual([
      "0.02", "0.05", "0.02", "0.01", "10000", "3", "1", "5", "3", "20", "3", "300", "4",
    ]);
    expect(screen.queryByLabelText("AI 過濾 1 的模型")).toBeNull();
  });

  test("shows and sends whatever defaults the backend reports instead of fixed ones", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    const { defaults } = RAW_OPTIONS;
    const options = backtestOptionsSchema.parse({
      ...RAW_OPTIONS,
      defaults: {
        ...defaults,
        execution: {
          ...defaults.execution,
          timeframe: "1m",
          entry_order: "market",
          taker_fee_pct: 0.075,
          slippage_pct: 0.03,
        },
        account: { ...defaults.account, initial_equity: 25000, leverage: 2 },
        risk: { ...defaults.risk, max_leverage: 10, max_drawdown_pct: null },
      },
    });
    renderForm({ options: readyOptions(options) });

    expect(checkedRadio("撮合時間框架 execution.timeframe")).toBe("1m");
    expect(checkedRadio("進場方式 execution.entry_order")).toBe("市價單 Market");
    expect([TAKER_FEE, SLIPPAGE, "起始資金 initial_equity", "槓桿 leverage"].map(valueOf)).toEqual([
      "0.075",
      "0.03",
      "25000",
      "2",
    ]);
    expect(valueOf("最大槓桿 max_leverage")).toBe("10");
    expect(valueOf(MAX_DRAWDOWN)).toBe("");

    await fillMinimal(user);
    await user.click(submitButton());
    await screen.findByRole("status");

    const [body] = sentBodies(fetchMock);
    expect(body?.spec.execution).toMatchObject({
      timeframe: "1m",
      entry_order: "market",
      taker_fee_pct: 0.075,
      slippage_pct: 0.03,
    });
    expect(body?.spec.account).toMatchObject({ initial_equity: 25000, leverage: 2 });
    expect(body?.spec.risk).toMatchObject({ max_leverage: 10, max_drawdown_pct: null });
  });

  test("lists the definitions with their timeframe and the symbols the backend has", () => {
    renderForm();

    const labelsIn = (legend: string) =>
      within(screen.getByRole("group", { name: legend }))
        .getAllByRole("checkbox")
        .map((box) => box.closest("label")?.textContent);
    expect(labelsIn("Setup 定義")).toEqual([
      "breaker_retest_1h（1H）",
      "judas_swing_15m（15m）",
      "order_block_retest_1h（1H）",
      "ote_entry_1h（1H）",
      "silver_bullet_5m（5m）",
      "sweep_mss_fvg_15m（15m）",
    ]);
    expect(labelsIn("標的")).toEqual(["BTC-USDT-SWAP", "ETH-USDT-SWAP"]);
    expect(screen.getByText("最多 12 份；括號裡是 Setup 所在的時間框架。")).toBeTruthy();
  });

  test("states near the fees that costs are always included and the defaults are not a quote", () => {
    renderForm();

    expect(
      screen.getByText(/回測一定包含交易成本.*不是任何交易所的報價，請依實際費率調整。/),
    ).toBeTruthy();
  });

  test("shows no error before the first submit, then points out what is missing and sends nothing", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    expect(alerts()).toEqual([]);

    await user.click(submitButton());

    expect(alerts()).toEqual([
      "請輸入回測名稱。",
      "請至少選擇一份 Setup 定義。",
      "請至少選擇一個標的。",
      "請輸入開始時間。",
      "請輸入結束時間。",
    ]);
    expect(sentBodies(fetchMock)).toEqual([]);
  });

  test("refuses a zero taker fee without sending any request, until a fee is entered", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    type(TAKER_FEE, "0");

    await user.click(submitButton());

    expect(alerts()).toEqual(["請輸入大於 0、不超過 5 的數值：回測必須包含手續費。"]);
    expect(fetchMock).not.toHaveBeenCalled();

    type(TAKER_FEE, "0.06");

    expect(alerts()).toEqual([]);
  });

  test("refuses slippage and spread that are both zero without sending any request", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    type(SLIPPAGE, "0");
    type(SPREAD, "0");

    await user.click(submitButton());

    expect(alerts()).toEqual(["滑價與點差不可以都是 0：回測必須包含滑價。"]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("refuses an execution timeframe coarser than the smallest chosen definition and explains why", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    await user.click(screen.getByRole("checkbox", { name: "silver_bullet_5m（5m）" }));
    await user.click(screen.getByRole("radio", { name: "15m" }));

    await user.click(submitButton());

    expect(screen.getByText(/目前所選定義裡最小的是 5m（silver_bullet_5m）。/)).toBeTruthy();
    expect(alerts()).toEqual([
      "撮合時間框架（15m）不可以大於所選 Setup 定義裡最小的時間框架（5m，silver_bullet_5m）：" +
        "撮合用的 K 線不可以比 Setup 所在的時間框架粗。請改用 5m 或更小的時間框架，或取消那份定義。",
    ]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("opens the advanced settings when a risk limit is out of range", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    type(MAX_DRAWDOWN, "150");
    const advanced = screen.getByText(ADVANCED).closest("details");
    expect(advanced?.open).toBe(false);

    await user.click(submitButton());

    expect(advanced?.open).toBe(true);
    expect(alerts()).toEqual(["請輸入大於 0、不超過 100 的數值，或留白表示不限制。"]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("checks an AI threshold against the range of the chosen kind of model", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    await addFilter(user, 1, CLASSIFICATION_MODEL_ID, "1.5");

    await user.click(submitButton());

    expect(screen.getByText(/^校準後的停利機率下限（0 到 1）/)).toBeTruthy();
    expect(alerts()).toEqual([
      "分類模型的門檻是校準後的停利機率下限，請輸入 0 到 1 之間的數值。",
    ]);
    expect(fetchMock).not.toHaveBeenCalled();

    await user.selectOptions(screen.getByLabelText("AI 過濾 1 的模型"), REGRESSION_MODEL_ID);

    expect(screen.getByText(/^預測淨 R 的下限（-100 到 100）/)).toBeTruthy();
    expect(alerts()).toEqual([]);

    type("AI 過濾 1 的門檻", "150");

    expect(alerts()).toEqual(["迴歸模型的門檻是預測淨 R 的下限，請輸入 -100 到 100 之間的數值。"]);
  });

  test("stops offering AI filters at the backend's maximum", async () => {
    const user = userEvent.setup();
    const limits = { ...BACKTEST_OPTIONS.limits, max_ai_filters: 2 };
    renderForm({ options: readyOptions({ ...BACKTEST_OPTIONS, limits }) });

    await user.click(screen.getByRole("button", { name: "新增 AI 過濾" }));
    await user.click(screen.getByRole("button", { name: "新增 AI 過濾" }));

    expect(screen.getAllByRole("combobox")).toHaveLength(2);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "已達上限（最多 2 個）" }).disabled,
    ).toBe(true);
  });

  test("refuses the same model on two AI filters", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    await addFilter(user, 1, CLASSIFICATION_MODEL_ID, "0.55");
    await addFilter(user, 2, CLASSIFICATION_MODEL_ID, "0.6");

    await user.click(submitButton());

    expect(alerts()).toEqual(["這個模型已經在另一列選過了：同一個模型只能用一次。"]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("removes an AI filter and keeps the others as they were", async () => {
    const user = userEvent.setup();
    renderForm();
    await addFilter(user, 1, CLASSIFICATION_MODEL_ID, "0.55");
    await addFilter(user, 2, REGRESSION_MODEL_ID, "0.2");

    await user.click(screen.getByRole("button", { name: "移除 AI 過濾 1" }));

    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.getByLabelText<HTMLSelectElement>("AI 過濾 1 的模型").value).toBe(
      REGRESSION_MODEL_ID,
    );
    expect(valueOf("AI 過濾 1 的門檻")).toBe("0.2");
  });

  test("sends the settings as numbers and leaves out the AI filters when there are none", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());
    await screen.findByRole("status");

    const bodies = sentBodies(fetchMock);
    expect(bodies).toEqual([MINIMAL_BODY]);
    expect(Object.keys(bodies[0]?.spec ?? {})).not.toContain("ai_filters");
  });

  test("sends null for the limits left blank, whole numbers for counts, and every choice that was made", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    renderForm();
    await fillMinimal(user);
    await user.click(screen.getByRole("checkbox", { name: "ETH-USDT-SWAP" }));
    await user.click(screen.getByRole("checkbox", { name: "breaker_retest_1h（1H）" }));
    await user.click(screen.getByRole("radio", { name: "1m" }));
    await user.click(screen.getByRole("radio", { name: "市價單 Market" }));
    type(TAKER_FEE, "0.06");
    type("每筆風險 % risk_pct", "0.5");
    type("單日最大虧損 % max_daily_loss_pct", "");
    type(MAX_DRAWDOWN, "");
    type("最多同時持有部位數 max_open_positions", "7");
    type("總曝險上限 % max_total_exposure_pct", "");
    type("最多連續虧損筆數 max_consecutive_losses", "");
    await addFilter(user, 1, CLASSIFICATION_MODEL_ID, "0.55");
    await addFilter(user, 2, REGRESSION_MODEL_ID, "-0.25");

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        name: "rule-2026",
        spec: {
          ...MINIMAL_BODY.spec,
          symbols: ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
          definitions: ["breaker_retest_1h", "order_block_retest_1h"],
          execution: {
            ...MINIMAL_BODY.spec.execution,
            timeframe: "1m",
            entry_order: "market",
            taker_fee_pct: 0.06,
          },
          account: {
            initial_equity: 10000,
            leverage: 3,
            sizing: { method: "fixed_fractional", risk_pct: 0.5 },
          },
          risk: {
            max_leverage: 5,
            max_daily_loss_pct: null,
            max_drawdown_pct: null,
            max_open_positions: 7,
            max_total_exposure_pct: null,
            max_consecutive_losses: null,
          },
          ai_filters: [
            { model_id: CLASSIFICATION_MODEL_ID, threshold: 0.55 },
            { model_id: REGRESSION_MODEL_ID, threshold: -0.25 },
          ],
        },
      },
    ]);
  });

  test("names the backtest the backend created and links to it", async () => {
    const user = userEvent.setup();
    stubCreate();
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("status")).textContent).toBe(
      "已建立回測 rule-2026-pending（等待中 · 0f7d6f0e），進度會顯示在回測清單。檢視這個回測",
    );
    expect(screen.getByRole("link", { name: "檢視這個回測" }).getAttribute("href")).toBe(
      `/backtests/${PENDING_JOB.id}`,
    );
    expect(alerts()).toEqual([]);
  });

  test("shows the backend's validation message as it is when the request is rejected", async () => {
    const user = userEvent.setup();
    stubCreate(ZERO_FEE_RESPONSE);
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toBe(
      "建立回測的請求失敗execution.taker_fee_pct 必須大於 0：回測必須包含手續費VALIDATION_ERROR · HTTP 422",
    );
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("shows why the backend refuses a model for this backtest", async () => {
    const user = userEvent.setup();
    stubCreate(MODEL_NOT_USABLE_RESPONSE);
    renderForm();
    await fillMinimal(user);
    await addFilter(user, 1, REGRESSION_MODEL_ID, "0.2");

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toBe(
      "建立回測的請求失敗模型 expected-r-lgbm v4 不能用在這個回測：Setup 定義 silver_bullet_5m 不在它訓練用的資料集裡MODEL_NOT_USABLE · HTTP 422",
    );
  });

  test("says the queue is full, in the backend's words, when too many backtests are in progress", async () => {
    const user = userEvent.setup();
    stubCreate(TOO_MANY_ACTIVE_RESPONSE);
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toBe(
      "建立回測的請求失敗等待中與執行中的回測已經有 20 個（上限 20 個）：請等它們完成再建立新的回測TOO_MANY_ACTIVE_BACKTESTS · HTTP 429",
    );
    expect(screen.queryByRole("status")).toBeNull();
  });

  test.each([
    ["a model the backend cannot find", MODEL_NOT_FOUND_RESPONSE, "找不到模型 e081ceec-4a53-403b-b0e6-24e91e3f7302MODEL_NOT_FOUND · HTTP 422"],
    ["a symbol the backend cannot find", SYMBOL_NOT_FOUND_RESPONSE, "找不到標的 BTC-USDT-SWAP（交易所 okx）SYMBOL_NOT_FOUND · HTTP 422"],
  ])("shows the backend's message and code for %s", async (_label, response, expected) => {
    const user = userEvent.setup();
    stubCreate(response);
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toBe(`建立回測的請求失敗${expected}`);
  });

  test("drops an earlier backend error when the next attempt does not pass the form's own checks", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate(ZERO_FEE_RESPONSE);
    renderForm();
    await fillMinimal(user);
    await user.click(submitButton());
    await screen.findByRole("alert");

    type("回測名稱", "");
    await user.click(submitButton());

    expect(alerts()).toEqual(["請輸入回測名稱。"]);
    expect(sentBodies(fetchMock)).toHaveLength(1);
  });

  test("shows that the request is on its way and does not accept a second one meanwhile", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "送出中…" });
    expect(button.disabled).toBe(true);
  });

  test("says the models could not be loaded, offers a retry, and still creates a backtest without them", async () => {
    const user = userEvent.setup();
    const fetchMock = stubCreate();
    const onRetryModels = vi.fn();
    renderForm({ models: UNAVAILABLE, onRetryModels });

    await user.click(screen.getByRole("button", { name: "重試" }));
    await fillMinimal(user);
    await user.click(submitButton());

    expect(await screen.findByText(/已建立回測/)).toBeTruthy();
    expect(screen.getByText(/無法載入模型清單/).textContent).toBe(
      "無法載入模型清單 (BACKEND_UNREACHABLE)",
    );
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(onRetryModels).toHaveBeenCalledOnce();
    expect(sentBodies(fetchMock)).toEqual([MINIMAL_BODY]);
  });

  test("lets the user retry when the symbols cannot be loaded", async () => {
    const user = userEvent.setup();
    const onRetrySymbols = vi.fn();
    renderForm({ symbols: UNAVAILABLE, onRetrySymbols });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByRole("status").textContent).toBe("無法載入標的清單 (BACKEND_UNREACHABLE)");
    expect(onRetrySymbols).toHaveBeenCalledOnce();
  });
});
