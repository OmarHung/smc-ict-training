// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { AGENT_PATHS, RAW_OBSERVATION } from "@/test/agentFixtures";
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

import { OverviewDashboard } from "./OverviewDashboard";

const ONLINE = {
  [HEALTH_PATH]: successResponse(HEALTH_REPORT),
  [SYSTEM_INFO_PATH]: successResponse(SYSTEM_INFO),
  [AGENT_PATHS.observations]: successResponse([]),
};

const OFFLINE = {
  [HEALTH_PATH]: BACKEND_UNREACHABLE_RESPONSE,
  [SYSTEM_INFO_PATH]: BACKEND_UNREACHABLE_RESPONSE,
  [AGENT_PATHS.observations]: BACKEND_UNREACHABLE_RESPONSE,
};

function region(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("OverviewDashboard", () => {
  test("says it is checking before the backend answers", () => {
    stubBackend(ONLINE);

    renderWithProviders(<OverviewDashboard />);

    expect(screen.getByText("正在檢查系統狀態…")).toBeTruthy();
    expect(region("系統狀態 System Health").getAttribute("aria-busy")).toBe("true");
  });

  test("shows what the backend reports once it answers", async () => {
    stubBackend(ONLINE);

    renderWithProviders(<OverviewDashboard />);

    expect(await screen.findByText("4 個元件中有 1 個異常：worker。")).toBeTruthy();
    const health = region("系統狀態 System Health");
    expect(within(health).getByText("部分異常")).toBeTruthy();
    expect(within(health).getAllByRole("row")).toHaveLength(5);
    expect(await within(region("設定 Configuration")).findByText("okx")).toBeTruthy();
    expect(within(region("模組路線圖 Roadmap")).getAllByRole("listitem")).toHaveLength(3);
  });

  test("requests only the same-origin proxy paths", async () => {
    const fetchMock = stubBackend(ONLINE);

    renderWithProviders(<OverviewDashboard />);
    await screen.findByText("4 個元件中有 1 個異常：worker。");

    const paths = fetchMock.mock.calls.map(([input]) => input);
    expect(new Set(paths)).toEqual(new Set([HEALTH_PATH, SYSTEM_INFO_PATH, AGENT_PATHS.observations]));
  });

  test("links straight to a running observation and shows when it awaits the first signal", async () => {
    stubBackend({
      ...ONLINE,
      [AGENT_PATHS.observations]: successResponse([{ ...RAW_OBSERVATION, setup_count: null }]),
    });
    renderWithProviders(<OverviewDashboard />);

    const link = await screen.findByRole("link", { name: "查看目前的 AI 旁觀" });
    expect(link.getAttribute("href")).toBe(`/agents/observations/${RAW_OBSERVATION.id}`);
    expect(screen.getByText("正在等待第一個符合策略的訊號。")).toBeTruthy();
  });

  test("shows the report the backend sends with a 503 when the system is down", async () => {
    const components = {
      database: { status: "down", detail: "connection refused", latency_ms: null },
    } as const;
    stubBackend({
      ...ONLINE,
      [HEALTH_PATH]: successResponse({ ...HEALTH_REPORT, status: "down", components }, 503),
    });

    renderWithProviders(<OverviewDashboard />);

    expect(await screen.findByText("1 個元件中有 1 個異常：database。")).toBeTruthy();
    expect(screen.getAllByText("connection refused").length).toBeGreaterThan(0);
  });

  test("shows an error in every panel, and no values, when the backend is offline", async () => {
    stubBackend(OFFLINE);

    renderWithProviders(<OverviewDashboard />);

    expect(await screen.findByText("目前連不上後端，無法確認各元件的狀態。")).toBeTruthy();
    expect(within(region("系統狀態 System Health")).getByText("離線")).toBeTruthy();
    expect(screen.getByText("無法取得系統狀態")).toBeTruthy();
    expect(await screen.findByText("無法取得系統設定")).toBeTruthy();
    expect(screen.getByText("無法取得模組清單")).toBeTruthy();
    expect(screen.getAllByText("BACKEND_UNREACHABLE · HTTP 502")).toHaveLength(3);
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.queryByText(/Phase|okx|UTC/)).toBeNull();
  });

  test("asks the backend again when re-check is pressed", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend(ONLINE);
    renderWithProviders(<OverviewDashboard />);
    await screen.findByText("4 個元件中有 1 個異常：worker。");
    await within(region("設定 Configuration")).findByText("okx");

    await user.click(screen.getByRole("button", { name: "重新檢查" }));

    await waitFor(() => {
      expect(countRequests(fetchMock, HEALTH_PATH)).toBe(2);
      expect(countRequests(fetchMock, SYSTEM_INFO_PATH)).toBe(2);
    });
  });

  test("recovers when the backend comes back and retry is pressed", async () => {
    const user = userEvent.setup();
    const routes = { ...OFFLINE };
    stubBackend(routes);
    renderWithProviders(<OverviewDashboard />);
    const health = region("系統狀態 System Health");
    await within(health).findByText("無法取得系統狀態");

    routes[HEALTH_PATH] = successResponse({ ...HEALTH_REPORT, status: "ok" });
    await user.click(within(health).getByRole("button", { name: "重試" }));

    expect(await within(health).findAllByRole("row")).toHaveLength(5);
    expect(screen.queryByText("無法取得系統狀態")).toBeNull();
  });

  test("stops showing health data as current once the backend goes offline", async () => {
    const user = userEvent.setup();
    const routes = { ...ONLINE };
    stubBackend(routes);
    renderWithProviders(<OverviewDashboard />);
    await screen.findByText("4 個元件中有 1 個異常：worker。");
    await within(region("設定 Configuration")).findByText("okx");

    routes[HEALTH_PATH] = BACKEND_UNREACHABLE_RESPONSE;
    routes[SYSTEM_INFO_PATH] = BACKEND_UNREACHABLE_RESPONSE;
    await user.click(screen.getByRole("button", { name: "重新檢查" }));

    expect(await screen.findByText("無法取得系統狀態")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    // 設定很少變動：繼續顯示先前的內容，但標示為未更新。
    expect(within(region("設定 Configuration")).getByText("okx")).toBeTruthy();
    expect(await screen.findAllByText(/無法更新，顯示的是先前取得的資料/)).toHaveLength(2);
  });
});
