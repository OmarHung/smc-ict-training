// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { HEALTH_REPORT, SYSTEM_INFO } from "@/test/fixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  HEALTH_PATH,
  stubBackend,
  successResponse,
  SYSTEM_INFO_PATH,
} from "@/test/stubBackend";

import { AppShell } from "./AppShell";

vi.mock("next/link", () => import("@/test/LinkStub"));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

const ONLINE = {
  [HEALTH_PATH]: successResponse(HEALTH_REPORT),
  [SYSTEM_INFO_PATH]: successResponse(SYSTEM_INFO),
};

const OFFLINE = {
  [HEALTH_PATH]: BACKEND_UNREACHABLE_RESPONSE,
  [SYSTEM_INFO_PATH]: BACKEND_UNREACHABLE_RESPONSE,
};

function renderShell() {
  renderWithProviders(
    <AppShell>
      <p>頁面內容</p>
    </AppShell>,
  );
}

function topBar(): HTMLElement {
  return screen.getByRole("banner");
}

function sidebar(): HTMLElement {
  return screen.getByRole("complementary");
}

/** 手機版的導覽選單（原生 dialog）。 */
function menu(): HTMLDialogElement {
  const dialog = screen.getByLabelText("導覽選單");
  if (!(dialog instanceof HTMLDialogElement)) {
    throw new Error("navigation menu is not a dialog");
  }
  return dialog;
}

/** 狀態列某一格（dt 標籤旁邊的 dd）的內容。 */
function statusCell(label: string): string | null {
  return within(topBar()).getByText(label).nextElementSibling?.textContent ?? null;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AppShell", () => {
  test("renders the page inside the main landmark", () => {
    stubBackend(ONLINE);

    renderShell();

    expect(within(screen.getByRole("main")).getByText("頁面內容")).toBeTruthy();
    expect(screen.getByRole("link", { name: "跳到主要內容" }).getAttribute("href")).toBe(
      "#main-content",
    );
  });

  test("shows the system status, environment, version and live trading flag", async () => {
    stubBackend(ONLINE);

    renderShell();

    expect(await within(topBar()).findByText("LIVE TRADING: DISABLED")).toBeTruthy();
    await waitFor(() => expect(statusCell("系統狀態")).toBe("部分異常"));
    expect(statusCell("環境")).toBe("development");
    expect(statusCell("版本")).toBe("0.1.0");
  });

  test("raises the flag when the backend reports live trading enabled", async () => {
    stubBackend({
      ...ONLINE,
      [SYSTEM_INFO_PATH]: successResponse({ ...SYSTEM_INFO, live_trading_enabled: true }),
    });

    renderShell();

    expect(await within(topBar()).findByText("LIVE TRADING: ENABLED")).toBeTruthy();
  });

  test("lists the modules from the backend in the sidebar, none of them clickable", async () => {
    stubBackend(ONLINE);

    renderShell();

    expect(await within(sidebar()).findByText("Phase 1 · 可用")).toBeTruthy();
    expect(within(sidebar()).getByText("Phase 2 · 規劃中")).toBeTruthy();
    expect(within(sidebar()).getByText("Phase 3 · 開發中")).toBeTruthy();
    // 側邊欄的連結只有導覽的頁面；fixture 裡的模組都還沒上線，不會多出連結。
    const links = within(sidebar()).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "總覽 Overview",
      "監控 Monitoring",
      "資料收集 Collection",
      "K 線圖 Chart",
      "SMC / ICT 分析 Analysis",
      "資料集 Datasets",
      "訓練與模型 Models",
      "策略研究 Research",
      "回測與績效 Backtests",
      "模擬交易帳戶 Paper Trading",
      "旁觀 Observations",
      "審查 Reviews",
      "題庫評估 Evaluations",
      "知識庫 Knowledge",
      "交易記憶 Memory",
    ]);
  });

  test("shows offline and unknown, never disabled, when the backend is unreachable", async () => {
    stubBackend(OFFLINE);

    renderShell();

    await waitFor(() => expect(statusCell("系統狀態")).toBe("離線"));
    expect(statusCell("環境")).toBe("—");
    expect(statusCell("版本")).toBe("—");
    expect(within(topBar()).getByText("LIVE TRADING: UNKNOWN")).toBeTruthy();
    expect(within(topBar()).queryByText("LIVE TRADING: DISABLED")).toBeNull();
    expect(await within(sidebar()).findByRole("status")).toHaveProperty(
      "textContent",
      "無法載入模組清單 (BACKEND_UNREACHABLE)",
    );
    expect(within(sidebar()).queryByText(/Phase/)).toBeNull();
  });

  test("asks the backend once per endpoint however many parts show the answer", async () => {
    const fetchMock = stubBackend(ONLINE);

    renderShell();
    await within(sidebar()).findByText("Phase 1 · 可用");

    expect(countRequests(fetchMock, HEALTH_PATH)).toBe(1);
    expect(countRequests(fetchMock, SYSTEM_INFO_PATH)).toBe(1);
  });

  test("opens and closes the navigation menu on small screens", async () => {
    const user = userEvent.setup();
    stubBackend(ONLINE);
    renderShell();
    expect(menu().open).toBe(false);

    await user.click(within(topBar()).getByRole("button", { name: "開啟導覽選單" }));
    expect(menu().open).toBe(true);

    await user.click(within(menu()).getByLabelText("關閉導覽選單"));
    expect(menu().open).toBe(false);
  });

  test("closes the navigation menu after a link in it is followed", async () => {
    const user = userEvent.setup();
    stubBackend(ONLINE);
    renderShell();
    await user.click(within(topBar()).getByRole("button", { name: "開啟導覽選單" }));

    await user.click(within(menu()).getByText("總覽 Overview"));

    expect(menu().open).toBe(false);
  });
});
