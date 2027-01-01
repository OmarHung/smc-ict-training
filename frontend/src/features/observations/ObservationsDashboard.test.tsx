// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  AGENT_PATHS,
  OFFLINE_OPTIONS,
  PAID_OPTIONS,
  RAW_OBSERVATION,
  RAW_REVIEW,
} from "@/test/agentFixtures";
import { fill, postedBody, press } from "@/test/formActions";
import { PAPER_PATHS, PAPER_SESSIONS, RUNNING_ID, RUNNING_SESSION } from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";

import { ObservationsDashboard } from "./ObservationsDashboard";

const push = vi.fn();
let searchParams: URLSearchParams;
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => searchParams,
}));
vi.mock("next/link", () => import("@/test/LinkStub"));

const ROUTES: Record<string, StubResponse> = {
  [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
  [AGENT_PATHS.observations]: successResponse([{ ...RAW_OBSERVATION, account_id: "another-account" }]),
  [AGENT_PATHS.reviews]: successResponse([RAW_REVIEW]),
  [AGENT_PATHS.createObservation]: successResponse({ ...RAW_OBSERVATION, id: "observation-new" }),
  [PAPER_PATHS.sessions]: successResponse(PAPER_SESSIONS),
};

function renderDashboard(overrides: Record<string, StubResponse> = {}, account?: string) {
  searchParams = new URLSearchParams(account ? { account } : undefined);
  const fetchMock = stubBackend({ ...ROUTES, ...overrides });
  renderWithProviders(<ObservationsDashboard />);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("ObservationsDashboard", () => {
  test("links each observation to its detail and says how many are active", async () => {
    renderDashboard();

    const link = await screen.findByRole("link", { name: RAW_OBSERVATION.name });
    expect(link.getAttribute("href")).toBe(`/agents/observations/${RAW_OBSERVATION.id}`);
    const action = screen.getByRole("link", { name: `查看旁觀 ${RAW_OBSERVATION.name}` });
    expect(action.getAttribute("href")).toBe(`/agents/observations/${RAW_OBSERVATION.id}`);
    expect(screen.getByText("有 1 份旁觀正在進行。")).toBeTruthy();
  });

  test("links to paper trading when there is no running account", async () => {
    renderDashboard({ [PAPER_PATHS.sessions]: successResponse([]) });

    const link = await screen.findByRole("link", { name: "先建立模擬交易帳戶" });
    expect(link.getAttribute("href")).toBe("/paper-trading");
  });

  test("preselects the account from the link and opens its existing observation", async () => {
    const fetchMock = renderDashboard(
      { [AGENT_PATHS.observations]: successResponse([RAW_OBSERVATION]) },
      RUNNING_ID,
    );

    const link = await screen.findByRole("link", { name: "查看現有旁觀" });
    expect(link.getAttribute("href")).toBe(`/agents/observations/${RAW_OBSERVATION.id}`);
    expect((screen.getByRole("combobox", { name: "模擬交易" }) as HTMLSelectElement).value).toBe(RUNNING_ID);
    expect(screen.queryByRole("button", { name: "開始旁觀" })).toBeNull();
    expect(postedBody(fetchMock, AGENT_PATHS.createObservation)).toBeUndefined();
  });

  test("starts watching a running account only after the cost is confirmed", async () => {
    const fetchMock = renderDashboard();
    // 只列出進行中的帳戶
    await screen.findByRole("option", { name: RUNNING_SESSION.name });
    expect(screen.getAllByRole("option")).toHaveLength(2);

    press("開始旁觀");
    expect(screen.getByText("請選一個進行中的模擬交易。")).toBeTruthy();
    fill("模擬交易", RUNNING_ID);
    fill("旁觀的名稱", "watch");
    press("開始旁觀");
    expect(screen.getByRole("alertdialog").textContent).toContain("每個 Setup 平均約 US$0.30");
    expect(postedBody(fetchMock, AGENT_PATHS.createObservation)).toBeUndefined();

    press("確定開始");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/agents/observations/observation-new"));
    expect(postedBody(fetchMock, AGENT_PATHS.createObservation)).toMatchObject({
      account_id: RUNNING_ID,
      name: "watch",
      max_setups: 100,
      max_total_tokens: 3_000_000,
    });
  });

  test("cancelling the confirmation sends nothing", async () => {
    const fetchMock = renderDashboard();
    await screen.findByRole("option", { name: RUNNING_SESSION.name });
    fill("模擬交易", RUNNING_ID);
    fill("旁觀的名稱", "watch");
    press("開始旁觀");
    press("取消");

    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement?.textContent).toBe("開始旁觀");
    expect(postedBody(fetchMock, AGENT_PATHS.createObservation)).toBeUndefined();
  });

  test("shows why the backend refused", async () => {
    renderDashboard({
      [AGENT_PATHS.options]: successResponse(OFFLINE_OPTIONS),
      [AGENT_PATHS.createObservation]: {
        status: 409,
        body: {
          success: false,
          data: null,
          error: { code: "CONFLICT", message: "這個帳戶已經有旁觀", details: null },
          meta: null,
        },
      },
    });
    await screen.findByRole("option", { name: RUNNING_SESSION.name });
    fill("模擬交易", RUNNING_ID);
    fill("旁觀的名稱", "watch");
    press("開始旁觀");
    expect(screen.getByRole("alertdialog").textContent).toContain("不會產生費用");
    press("確定開始");

    expect(await screen.findByText("這個帳戶已經有旁觀")).toBeTruthy();
  });
});
