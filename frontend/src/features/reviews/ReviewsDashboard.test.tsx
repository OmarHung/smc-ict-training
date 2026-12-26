// @vitest-environment happy-dom
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  AGENT_PATHS,
  DISABLED_OPTIONS,
  PAID_OPTIONS,
  RAW_COMPARISON,
  RAW_OBSERVATION,
  RAW_REVIEW,
  RAW_REVIEW_FAILED,
  RAW_REVIEW_MULTI,
  RAW_REVIEW_OTHER,
  SPEC,
} from "@/test/agentFixtures";
import { BACKTEST_PATHS, backtestPath, RAW_JOBS, RULE_JOB } from "@/test/backtestFixtures";
import { fill, postedBody, press } from "@/test/formActions";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";

import { ReviewsDashboard } from "./ReviewsDashboard";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => import("@/test/LinkStub"));

const COMPARE_PATH = `${AGENT_PATHS.createReview}/compare?ids=${RAW_REVIEW_MULTI.id}&ids=${RAW_REVIEW.id}`;
const ROUTES: Record<string, StubResponse> = {
  [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
  [AGENT_PATHS.reviews]: successResponse([
    RAW_REVIEW,
    RAW_REVIEW_MULTI,
    RAW_REVIEW_OTHER,
    RAW_REVIEW_FAILED,
    RAW_OBSERVATION,
  ]),
  [BACKTEST_PATHS.backtests]: successResponse(RAW_JOBS),
  [backtestPath(RULE_JOB.id)]: successResponse({
    spec: { ...SPEC, llm_reviews: [{ review_set_id: "old" }] },
  }),
  [AGENT_PATHS.createReview]: successResponse({ ...RAW_REVIEW, id: "review-new" }),
  [COMPARE_PATH]: successResponse(RAW_COMPARISON),
};

function renderDashboard(overrides: Record<string, StubResponse> = {}) {
  const fetchMock = stubBackend({ ...ROUTES, ...overrides });
  renderWithProviders(<ReviewsDashboard />);
  return fetchMock;
}

beforeEach(() => push.mockReset());
afterEach(() => vi.unstubAllGlobals());

describe("ReviewsDashboard", () => {
  test("lists the reviews without the observations the backend also returns", async () => {
    renderDashboard();

    const link = await screen.findByRole("link", { name: RAW_REVIEW.name });
    expect(link.getAttribute("href")).toBe(`/agents/reviews/${RAW_REVIEW.id}`);
    expect(screen.queryByText(RAW_OBSERVATION.name)).toBeNull();
    expect(screen.getByText("共 4 份審查。")).toBeTruthy();
    expect(screen.getByText("超過 max_setups")).toBeTruthy();
    expect(screen.getByText("US$5.81")).toBeTruthy();
  });

  test("lets only finished reviews of the same backtest be compared", async () => {
    renderDashboard();
    const checkbox = (name: string) =>
      screen.getByRole<HTMLInputElement>("checkbox", { name: `比較 ${name}` });
    await screen.findByRole("link", { name: RAW_REVIEW.name });

    expect(checkbox(RAW_REVIEW_FAILED.name).disabled).toBe(true);
    fireEvent.click(checkbox(RAW_REVIEW_MULTI.name));
    expect(checkbox(RAW_REVIEW_OTHER.name).disabled).toBe(true);
    fireEvent.click(checkbox(RAW_REVIEW.name));

    const card = await screen.findByText("不同的條件：Agent 分工。");
    expect(card).toBeTruthy();
    const quality = within(screen.getByRole("group", { name: "回答的品質與成本" }));
    expect(quality.getAllByText("27.4 秒")).toHaveLength(2);
    expect(screen.getByRole("group", { name: "知識截止日之後的比較" })).toBeTruthy();
    expect(screen.getByText("交易結果是照計畫下單的假設結果")).toBeTruthy();
  });

  test("says when the compared reviews have nothing to compare in trading", async () => {
    renderDashboard({
      [COMPARE_PATH]: successResponse({
        ...RAW_COMPARISON,
        differing_conditions: ["pipeline", "model"],
        trading: { after_cutoff: null, all: null },
      }),
    });
    await screen.findByRole("link", { name: RAW_REVIEW.name });
    fireEvent.click(screen.getByRole("checkbox", { name: `比較 ${RAW_REVIEW_MULTI.name}` }));
    fireEvent.click(screen.getByRole("checkbox", { name: `比較 ${RAW_REVIEW.name}` }));

    expect(await screen.findByText(/所以沒有交易面的比較/)).toBeTruthy();
    expect(screen.getByText(/差別不能歸因到其中任何一項/)).toBeTruthy();
  });

  test("does not send anything until the form is valid and the cost is confirmed", async () => {
    const fetchMock = renderDashboard();
    await screen.findByRole("button", { name: "建立審查" });
    await screen.findByRole("option", { name: new RegExp(RULE_JOB.name) });

    press("建立審查");
    expect(screen.getByText("請選一個已經完成的回測。")).toBeTruthy();

    fill("以哪一個回測為準", RULE_JOB.id);
    fill("審查的名稱", "my-review");
    press("建立審查");
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.textContent).toContain("依用量向你的 API 帳戶收費");
    expect(dialog.textContent).toContain("用到 token 上限時約");
    expect(postedBody(fetchMock, AGENT_PATHS.createReview)).toBeUndefined();

    press("確定建立");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/agents/reviews/review-new"));
    // 送回同一份回測設定，但不帶它自己重播過的審查
    expect(postedBody(fetchMock, AGENT_PATHS.createReview)).toEqual({
      name: "my-review",
      spec: SPEC,
      pipeline: "single_agent",
      disabled_sources: [],
      max_setups: 10,
      max_total_tokens: 1_000_000,
    });
  });

  test("offers no form when no LLM is enabled", async () => {
    renderDashboard({ [AGENT_PATHS.options]: successResponse(DISABLED_OPTIONS) });

    expect((await screen.findAllByText(/目前沒有啟用 LLM/)).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "建立審查" })).toBeNull();
  });

  test("explains when the backend cannot be reached", async () => {
    renderDashboard({ [AGENT_PATHS.reviews]: BACKEND_UNREACHABLE_RESPONSE });

    expect(await screen.findByText("目前無法取得審查。")).toBeTruthy();
    press("重新整理");
  });
});
