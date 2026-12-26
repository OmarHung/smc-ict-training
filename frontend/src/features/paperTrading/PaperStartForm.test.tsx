// @vitest-environment happy-dom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { MARKET_SYMBOLS } from "@/test/marketFixtures";
import {
  ALREADY_RUNNING_RESPONSE,
  commandResponse,
  NEW_ID,
  NEW_SESSION,
  PAPER_OPTIONS,
  PAPER_PATHS,
  PAPER_VALIDATION_RESPONSE,
  TOO_MANY_SESSIONS_RESPONSE,
} from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, type StubResponse } from "@/test/stubBackend";
import { CLASSIFICATION_MODEL_ID, MODELS } from "@/test/trainingFixtures";
import type { MarketSymbol } from "@/types/market";
import type { PaperOptions } from "@/types/paperTrading";
import type { Model } from "@/types/training";

import { PaperStartForm } from "./PaperStartForm";

vi.mock("next/link", () => import("@/test/LinkStub"));

type View<T> = ResourceView<readonly T[]>;

const OPTIONS: ResourceView<PaperOptions> = { kind: "ready", data: PAPER_OPTIONS, refreshError: null };
const SYMBOLS: View<MarketSymbol> = { kind: "ready", data: MARKET_SYMBOLS, refreshError: null };
const MODELS_VIEW: View<Model> = { kind: "ready", data: MODELS, refreshError: null };
const UNAVAILABLE = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

const NAME = "模擬交易名稱";
const MAX_DAYS = "最多進行幾天 max_days";
const TAKER_FEE = "吃單手續費 % taker_fee_pct";
const SUBMIT = "開始模擬交易";

/** 預設值都沒有改、只填了必填內容時送出的 body：沒有時間範圍，有後端預設的天數。 */
const MINIMAL_BODY = {
  name: "paper-new",
  max_days: 30,
  spec: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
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
  options?: ResourceView<PaperOptions>;
  symbols?: View<MarketSymbol>;
  models?: View<Model>;
  onRetryOptions?: () => void;
  onRetrySymbols?: () => void;
  onRetryModels?: () => void;
  onStarted?: (sessionId: string) => void;
};

function renderForm({
  options = OPTIONS,
  symbols = SYMBOLS,
  models = MODELS_VIEW,
  onRetryOptions = vi.fn(),
  onRetrySymbols = vi.fn(),
  onRetryModels = vi.fn(),
  onStarted = vi.fn(),
}: FormOptions = {}) {
  renderWithProviders(
    <PaperStartForm
      modelsView={models}
      onRetryModels={onRetryModels}
      onRetryOptions={onRetryOptions}
      onRetrySymbols={onRetrySymbols}
      onStarted={onStarted}
      optionsView={options}
      symbolsView={symbols}
    />,
  );
}

function stubStart(response: StubResponse = commandResponse(NEW_SESSION, 201)) {
  return stubBackend({ [PAPER_PATHS.start]: response });
}

function sentBodies(fetchMock: ReturnType<typeof stubBackend>): unknown[] {
  return fetchMock.mock.calls
    .filter(([path]) => path === PAPER_PATHS.start)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function valueOf(label: string): string {
  return screen.getByLabelText<HTMLInputElement>(label).value;
}

type User = ReturnType<typeof userEvent.setup>;

/** 填好可以送出的最小內容：名稱、一份 1H 的定義、BTC。 */
async function fillMinimal(user: User) {
  type(NAME, "paper-new");
  await user.click(screen.getByRole("checkbox", { name: "order_block_retest_1h（1H）" }));
  await user.click(screen.getByRole("checkbox", { name: "BTC-USDT-SWAP" }));
}

function submitButton(): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name: /^開始模擬交易$|送出中/ });
}

function alerts(): (string | null)[] {
  return screen.queryAllByRole("alert").map((alert) => alert.textContent);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PaperStartForm", () => {
  test("shows no form and no defaults while the options are loading", () => {
    renderForm({ options: { kind: "loading" } });

    expect(screen.getByRole("status").textContent).toBe("正在讀取模擬交易的選項與預設值…");
    expect(screen.queryByRole("button", { name: SUBMIT })).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  test("says the options could not be loaded and offers a retry instead of a form", async () => {
    const user = userEvent.setup();
    const onRetryOptions = vi.fn();
    renderForm({ options: UNAVAILABLE, onRetryOptions });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得模擬交易的選項")).toBeTruthy();
    expect(screen.queryByRole("button", { name: SUBMIT })).toBeNull();
    expect(onRetryOptions).toHaveBeenCalledOnce();
  });

  test("starts with nothing chosen and every setting at the backend default", () => {
    renderForm();

    expect(screen.getByRole("region", { name: "開始模擬交易 Start Paper Trading" })).toBeTruthy();
    expect(valueOf(NAME)).toBe("");
    expect(valueOf(MAX_DAYS)).toBe("30");
    expect(screen.getAllByRole<HTMLInputElement>("checkbox").some((box) => box.checked)).toBe(false);
    expect([TAKER_FEE, "起始資金 initial_equity", "槓桿 leverage", "最大槓桿 max_leverage"].map(valueOf))
      .toEqual(["0.05", "10000", "3", "5"]);
    expect(screen.queryByLabelText("AI 過濾 1 的模型")).toBeNull();
  });

  test("has no time range: the start is decided by the backend", () => {
    renderForm();

    expect(screen.queryByLabelText(/開始時間/)).toBeNull();
    expect(screen.queryByLabelText(/結束時間/)).toBeNull();
  });

  test("explains the day limit with the backend's default and maximum", () => {
    renderForm();

    expect(
      screen.getByText("到期自動停止。留白使用預設值（30 天），最多 365 天。"),
    ).toBeTruthy();
  });

  test("speaks of paper trading, not backtests, in every hint", () => {
    renderForm();

    const form = screen.getByRole("region", { name: "開始模擬交易 Start Paper Trading" });
    expect(form.textContent).not.toContain("回測");
    expect(
      screen.getByText(/模擬交易一定包含交易成本.*不是任何交易所的報價，請依實際費率調整。/),
    ).toBeTruthy();
  });

  test("states that orders are simulated and how many accounts may run at once", () => {
    renderForm();

    expect(
      screen.getByText(
        "送出之後由排程在背景處理；成交全部是模擬的，不會送出任何真實的委託。同時進行的模擬交易最多 3 個。",
      ),
    ).toBeTruthy();
  });

  test("shows no error before the first submit, then points out what is missing and sends nothing", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    renderForm();
    expect(alerts()).toEqual([]);

    await user.click(submitButton());

    expect(alerts()).toEqual([
      "請輸入模擬交易名稱。",
      "請至少選擇一份 Setup 定義。",
      "請至少選擇一個標的。",
    ]);
    expect(sentBodies(fetchMock)).toEqual([]);
  });

  test("sends the strategy without a time range and tells the page which account was created", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    const onStarted = vi.fn();
    renderForm({ onStarted });
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("status")).textContent).toBe(
      "已開始模擬交易 paper-new（進行中 · c4e2a6b8），下方已經切換到這個帳戶。第一根撮合 K 線收盤之後才會有帳戶的內容。",
    );
    expect(sentBodies(fetchMock)).toEqual([MINIMAL_BODY]);
    expect(onStarted).toHaveBeenCalledExactlyOnceWith(NEW_ID);
  });

  test("leaves the day limit out so the backend uses its default when the field is blank", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    renderForm();
    await fillMinimal(user);
    type(MAX_DAYS, "");

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([{ name: MINIMAL_BODY.name, spec: MINIMAL_BODY.spec }]);
  });

  test("sends the day limit the user entered", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    renderForm();
    await fillMinimal(user);
    type(MAX_DAYS, "7");

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([{ ...MINIMAL_BODY, max_days: 7 }]);
  });

  test.each(["0", "366", "2.5", "abc"])(
    "refuses a day limit of %s without sending any request",
    async (days) => {
      const user = userEvent.setup();
      const fetchMock = stubStart();
      renderForm();
      await fillMinimal(user);
      type(MAX_DAYS, days);

      await user.click(submitButton());

      expect(alerts()).toEqual(["請輸入 1 到 365 之間的整數，或留白使用預設值。"]);
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  test("refuses a zero taker fee and says paper trading must include fees", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    renderForm();
    await fillMinimal(user);
    type(TAKER_FEE, "0");

    await user.click(submitButton());

    expect(alerts()).toEqual(["請輸入大於 0、不超過 5 的數值：模擬交易必須包含手續費。"]);
    expect(fetchMock).not.toHaveBeenCalled();

    type(TAKER_FEE, "0.06");

    expect(alerts()).toEqual([]);
  });

  test("offers only as many model filters as paper trading allows", async () => {
    const user = userEvent.setup();
    renderForm();
    expect(
      screen.getByText(/^模擬交易一次最多使用 1 個模型。.*沒有通過啟用門檻的模型只能當作研究。$/),
    ).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "新增 AI 過濾" }));

    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "已達上限（最多 1 個）" }).disabled,
    ).toBe(true);
  });

  test("sends the chosen model and its threshold, and can take the filter away again", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    renderForm();
    await fillMinimal(user);
    await user.click(screen.getByRole("button", { name: "新增 AI 過濾" }));
    await user.selectOptions(screen.getByLabelText("AI 過濾 1 的模型"), CLASSIFICATION_MODEL_ID);
    type("AI 過濾 1 的門檻", "0.6");

    await user.click(submitButton());
    await screen.findByRole("status");

    expect(sentBodies(fetchMock)).toEqual([
      {
        ...MINIMAL_BODY,
        spec: {
          ...MINIMAL_BODY.spec,
          ai_filters: [{ model_id: CLASSIFICATION_MODEL_ID, threshold: 0.6 }],
        },
      },
    ]);

    await user.click(screen.getByRole("button", { name: /移除/ }));

    expect(screen.queryByLabelText("AI 過濾 1 的模型")).toBeNull();
  });

  test.each([
    [
      "the settings break a rule",
      PAPER_VALIDATION_RESPONSE,
      "開始模擬交易的請求失敗模擬交易一次只能使用一個模型（收到 2 個）VALIDATION_ERROR · HTTP 422",
    ],
    [
      "one with the same name is running",
      ALREADY_RUNNING_RESPONSE,
      "開始模擬交易的請求失敗已經有同名的模擬交易在進行：paper-silver-bulletPAPER_SESSION_ALREADY_RUNNING · HTTP 409",
    ],
    [
      "too many are running",
      TOO_MANY_SESSIONS_RESPONSE,
      "開始模擬交易的請求失敗進行中的模擬交易已達上限（3 個），請先停止其中一個TOO_MANY_PAPER_SESSIONS · HTTP 429",
    ],
  ])("shows the backend's own error when %s", async (_label, response, message) => {
    const user = userEvent.setup();
    stubStart(response);
    const onStarted = vi.fn();
    renderForm({ onStarted });
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(screen.queryByRole("status")).toBeNull();
    expect(onStarted).not.toHaveBeenCalled();
    expect(valueOf(NAME)).toBe("paper-new");
  });

  test("clears the backend's error once the form itself is invalid again", async () => {
    const user = userEvent.setup();
    stubStart(ALREADY_RUNNING_RESPONSE);
    renderForm();
    await fillMinimal(user);
    await user.click(submitButton());
    await screen.findByText("開始模擬交易的請求失敗");

    type(NAME, "");
    await user.click(submitButton());

    expect(screen.queryByText("開始模擬交易的請求失敗")).toBeNull();
    expect(alerts()).toEqual(["請輸入模擬交易名稱。"]);
  });

  test("says so when the worker could not be told to start right away", async () => {
    const user = userEvent.setup();
    stubStart(commandResponse(NEW_SESSION, 201, false));
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    expect((await screen.findByRole("status")).textContent).toContain(
      "沒有成功通知背景工作立刻處理，排程下一次執行時才會開始。",
    );
  });

  test("cannot be sent twice while the request is on its way", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    renderForm();
    await fillMinimal(user);

    await user.click(submitButton());

    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "送出中…" });
    expect(button.disabled).toBe(true);
    expect(
      screen.getByRole("region", { name: "開始模擬交易 Start Paper Trading" }).getAttribute("aria-busy"),
    ).toBe("true");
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
  });

  test("can still start a rule-only account when the models cannot be loaded", async () => {
    const user = userEvent.setup();
    const fetchMock = stubStart();
    const onRetryModels = vi.fn();
    renderForm({ models: UNAVAILABLE, onRetryModels });

    await user.click(screen.getByRole("button", { name: "重試" }));
    await fillMinimal(user);
    await user.click(submitButton());

    expect(await screen.findByText(/已開始模擬交易/)).toBeTruthy();
    expect(screen.getByText(/無法載入模型清單/).textContent).toBe(
      "無法載入模型清單 (BACKEND_UNREACHABLE)",
    );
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
