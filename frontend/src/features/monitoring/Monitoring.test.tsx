// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { postedBody, press } from "@/test/formActions";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { MonitoringBadge } from "./MonitoringBadge";
import { MonitoringDashboard } from "./MonitoringDashboard";
import { alertHref, describeCheck, presentCheck } from "./monitoringLabels";

vi.mock("next/link", () => import("@/test/LinkStub"));
afterEach(() => vi.unstubAllGlobals());

const PATH = "/api/v1/monitoring";
const resolvedPath = (offset: number) => `${PATH}/alerts/resolved?limit=20&offset=${offset}`;
const check = (name: string, status = "ok", finding_count = 0) => ({
  name,
  status,
  checked_at: "2026-12-27T01:00:00Z",
  subject_count: name === "observations" ? 0 : 1,
  finding_count,
});
const ALERT = {
  id: "alert-1",
  check_name: "market_feed",
  code: "feed_late",
  severity: "critical" as const,
  subject_type: "market_series",
  subject_id: "BTC 4H",
  subject_name: "BTC 4H",
  message: "BTC 4H 的行情中斷",
  details: {},
  first_seen_at: "2026-12-27T00:00:00Z",
  last_seen_at: "2026-12-27T01:00:00Z",
  resolved_at: null,
  acknowledged_at: null,
  acknowledged_by: null,
  notified_at: null,
};
const SEEN = {
  ...ALERT,
  id: "alert-2",
  severity: "warning",
  message: "回撤偏高",
  acknowledged_at: "2026-12-27T00:30:00Z",
};
const OVERVIEW = {
  checked_at: "2026-12-27T01:00:00Z",
  is_stale: false,
  interval_seconds: 300,
  review_trades: 40,
  notifications_enabled: false,
  unacknowledged_count: 0,
  checks: [check("paper_accounts"), check("market_feed"), check("observations")],
  alerts: [] as object[],
};
const WITH_ALERTS = { ...OVERVIEW, unacknowledged_count: 1, alerts: [ALERT, SEEN] };

function page(data: object[], total: number, offset = 0): StubResponse {
  return {
    status: 200,
    body: { success: true, data, error: null, meta: { total, limit: 20, offset } },
  };
}

function renderDashboard(overview: object, routes: Record<string, StubResponse> = {}) {
  const fetchMock = stubBackend({
    [PATH]: successResponse(overview),
    [resolvedPath(0)]: page([], 0),
    [`${PATH}/patterns`]: successResponse([]),
    [`${PATH}/models`]: successResponse(null),
    ...routes,
  });
  renderWithProviders(<MonitoringDashboard />);
  return fetchMock;
}

describe("MonitoringDashboard", () => {
  test("lists what is being checked even when nothing is wrong", async () => {
    renderDashboard(OVERVIEW);

    expect(await screen.findByText("目前沒有問題。")).toBeTruthy();
    const checks = within(screen.getByRole("list", { name: "檢查項目" }));
    expect(checks.getAllByText("正常")).toHaveLength(3);
    expect(checks.getByText("目前沒有要檢查的")).toBeTruthy();
    expect(screen.getByText(/每 5 分鐘檢查一次/)).toBeTruthy();
    expect(screen.getByText("ALERT_WEBHOOK_URL")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("never claims that all is well when the monitoring itself has stopped", async () => {
    renderDashboard({ ...OVERVIEW, is_stale: true, checked_at: null, checks: [] });

    expect((await screen.findByRole("alert")).textContent).toContain("監控沒有在跑");
    expect(screen.getByText(/不能確定真的沒有問題/)).toBeTruthy();
    expect(screen.queryByText("目前沒有問題。")).toBeNull();
  });

  test("marks an alert as seen", async () => {
    const path = `${PATH}/alerts/${ALERT.id}/acknowledge`;
    const fetchMock = renderDashboard(WITH_ALERTS, { [path]: successResponse(ALERT) });

    const alerts = within(await screen.findByRole("list", { name: "進行中的警示" }));
    expect(alerts.getByText("已看過")).toBeTruthy();
    expect(alerts.getAllByRole("link", { name: "前往查看" })[0]?.getAttribute("href")).toBe(
      "/market",
    );
    press(`看過了：${ALERT.message}`);
    await waitFor(() => expect(postedBody(fetchMock, path)).toBeNull());
  });

  test("says so when marking an alert fails", async () => {
    const path = `${PATH}/alerts/${ALERT.id}/acknowledge`;
    renderDashboard(WITH_ALERTS, { [path]: BACKEND_UNREACHABLE_RESPONSE });

    await screen.findByRole("list", { name: "進行中的警示" });
    press(`看過了：${ALERT.message}`);
    expect(await screen.findByText("沒有標示成功")).toBeTruthy();
  });

  test("sends a test notification only when one is configured", async () => {
    const path = `${PATH}/test-notification`;
    const fetchMock = renderDashboard(
      { ...OVERVIEW, notifications_enabled: true },
      { [path]: successResponse({ sent: true }) },
    );
    await screen.findByRole("button", { name: "送出測試通知" });
    expect(postedBody(fetchMock, path)).toBeUndefined();

    press("送出測試通知");
    expect((await screen.findByRole("status")).textContent).toContain("已送出");
  });

  test("shows why a test notification failed", async () => {
    renderDashboard(
      { ...OVERVIEW, notifications_enabled: true },
      { [`${PATH}/test-notification`]: BACKEND_UNREACHABLE_RESPONSE },
    );
    await screen.findByRole("button", { name: "送出測試通知" });
    press("送出測試通知");

    expect(await screen.findByText("測試通知沒有送出")).toBeTruthy();
  });

  test("pages through the resolved alerts", async () => {
    const old = (id: string) => ({ ...ALERT, id, message: id, resolved_at: ALERT.last_seen_at });
    renderDashboard(OVERVIEW, {
      [resolvedPath(0)]: page([old("第一頁")], 21),
      [resolvedPath(20)]: page([old("第二頁")], 21, 20),
    });
    await screen.findByText("第一頁");

    press("下一頁");
    expect(await screen.findByText("第二頁")).toBeTruthy();
  });

  test("explains when the backend cannot be reached", async () => {
    renderDashboard(OVERVIEW, { [PATH]: BACKEND_UNREACHABLE_RESPONSE });

    expect(await screen.findByText("目前無法取得監控的結果。")).toBeTruthy();
  });
});

describe("MonitoringBadge", () => {
  test.each([
    ["沒有警示", successResponse(OVERVIEW)],
    ["1 個警示", successResponse(WITH_ALERTS)],
    ["1 個已看過", successResponse({ ...OVERVIEW, alerts: [SEEN] })],
    ["監控已停止", successResponse({ ...OVERVIEW, is_stale: true })],
    ["無法取得", BACKEND_UNREACHABLE_RESPONSE],
  ])("says %s and links to the page", async (label, response) => {
    stubBackend({ [PATH]: response });
    renderWithProviders(<MonitoringBadge />);

    const link = (await screen.findByText(label)).closest("a");
    expect(link?.getAttribute("href")).toBe("/monitoring");
  });
});

describe("monitoringLabels", () => {
  test("links an alert to the page where it can be handled", () => {
    const subject = (subject_type: string) => alertHref({ ...ALERT, subject_type });
    expect(subject("paper_account")).toBe("/paper-trading");
    expect(subject("observation")).toBe("/agents/observations/BTC%204H");
    expect(subject("new_type")).toBeNull();
  });

  test("a check that failed is not the same as a problem", () => {
    expect(presentCheck({ ...check("x"), status: "error" }).label).toBe("檢查失敗");
    expect(presentCheck({ ...check("x"), status: "problem", finding_count: 2 }).label).toBe(
      "2 個問題",
    );
    expect(describeCheck("new_check")).toBe("new_check");
  });
});

describe("ModelDriftCard", () => {
  const PART = { status: "stable", score: 0.4, limit: 2.85, changed: [] as string[] };
  const MODEL = {
    key: "ob_retest_1h",
    name: "1H OB 篩選",
    window_start: "2026-06-29T00:00:00Z",
    sample_count: 124,
    min_samples: 100,
    outside_count: 3,
    problems: [] as string[],
    inputs: { ...PART, status: "drifted", score: 3.1, changed: ["atr_pct"] },
    outputs: PART,
    performance: { trades: 2, total_r: -1.25, decision: null },
  };
  const models = (data: object[]) => ({
    [`${PATH}/models`]: successResponse({ as_of: "2026-12-28T00:00:00Z", models: data }),
  });

  test("keeps the inputs and the scores apart", async () => {
    renderDashboard(OVERVIEW, models([MODEL]));

    const list = within(await screen.findByRole("list", { name: "模型漂移" }));
    expect(list.getByText("明顯不同")).toBeTruthy();
    expect(list.getByText("沒有明顯改變")).toBeTruthy();
    expect(list.getByText("atr_pct")).toBeTruthy();
    expect(list.getByText("2 筆，累計 -1.25R")).toBeTruthy();
    expect(screen.getByText(/不代表模型失效/)).toBeTruthy();
  });

  test("shows broken model files and models without enough data", async () => {
    const unknown = { ...PART, status: "not_checked", score: null, limit: null };
    const waiting = { ...PART, status: "insufficient", score: null };
    renderDashboard(
      OVERVIEW,
      models([
        { ...MODEL, problems: ["fill.txt 的內容和固定時不同"], inputs: unknown, outputs: unknown },
        { ...MODEL, key: "net", inputs: waiting, outputs: waiting, performance: null },
      ]),
    );

    expect(await screen.findByText("fill.txt 的內容和固定時不同")).toBeTruthy();
    expect(screen.getAllByText("沒有檢查")).toHaveLength(2);
    expect(screen.getAllByText("資料不足")).toHaveLength(2);
  });

  test("says so when nothing has been calculated yet", async () => {
    renderDashboard(OVERVIEW);
    expect(await screen.findByText(/還沒有算過模型漂移/)).toBeTruthy();
  });
});

describe("PatternHealthCard", () => {
  const PATTERN = {
    pattern: "displacement",
    label: "Displacement 後延續",
    timeframe: "4H",
    as_of: "2026-12-21T00:00:00Z",
    window_start: "2024-12-21T00:00:00Z",
    status: "worse",
    event_count: 429,
    difference: -0.0128,
    low: -0.065,
    high: 0.04,
    baseline_difference: 0.0841,
    z_score: -3.1,
  };
  const patterns = (data: object[]) => ({ [`${PATH}/patterns`]: successResponse(data) });

  test("compares each pattern with how it did when it was validated", async () => {
    const unknown = {
      ...PATTERN,
      timeframe: "1H",
      status: "insufficient",
      event_count: 0,
      difference: null,
      low: null,
      high: null,
      z_score: null,
    };
    renderDashboard(OVERVIEW, patterns([PATTERN, unknown]));

    const list = within(await screen.findByRole("list", { name: "型態準度" }));
    expect(list.getByText("明顯變差")).toBeTruthy();
    expect(list.getByText("-1.3")).toBeTruthy();
    expect(list.getAllByText("+8.4")).toHaveLength(2);
    expect(list.getByText("樣本不足")).toBeTruthy();
    expect(screen.getByText(/2026-12-21/)).toBeTruthy();
  });

  test("says so when nothing has been calculated yet", async () => {
    renderDashboard(OVERVIEW);
    expect(await screen.findByText(/還沒有結果/)).toBeTruthy();
  });
});
