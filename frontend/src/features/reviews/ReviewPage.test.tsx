// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  AGENT_PATHS,
  PAID_OPTIONS,
  RAW_REVIEW,
  RAW_REVIEW_DETAIL,
  RAW_REVIEW_FAILED,
  RAW_REVIEW_FAILED_DETAIL,
  RAW_RUN,
  SPEC,
} from "@/test/agentFixtures";
import { BACKTEST_PATHS } from "@/test/backtestFixtures";
import { fill, postedBody, press } from "@/test/formActions";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { ReviewPage } from "./ReviewPage";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => import("@/test/LinkStub"));

const RETRY_PATH = `${AGENT_PATHS.review(RAW_REVIEW_FAILED.id)}/retry`;
const REJECTED_RUNS = `${AGENT_PATHS.review(RAW_REVIEW.id)}/runs?limit=21&offset=0&outcome=reject`;
const ROUTES = {
  [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
  [AGENT_PATHS.review(RAW_REVIEW.id)]: successResponse(RAW_REVIEW_DETAIL),
  [AGENT_PATHS.runs(RAW_REVIEW.id)]: successResponse([RAW_RUN]),
  [REJECTED_RUNS]: successResponse([]),
  [AGENT_PATHS.review(RAW_REVIEW_FAILED.id)]: successResponse(RAW_REVIEW_FAILED_DETAIL),
  [AGENT_PATHS.runs(RAW_REVIEW_FAILED.id)]: successResponse([]),
  [RETRY_PATH]: successResponse(RAW_REVIEW_FAILED),
  [BACKTEST_PATHS.backtests]: successResponse({ id: "backtest-new" }),
};

afterEach(() => vi.unstubAllGlobals());

describe("ReviewPage", () => {
  test("shows the conclusions, the usage and the conditions", async () => {
    stubBackend(ROUTES);
    renderWithProviders(<ReviewPage reviewId={RAW_REVIEW.id} />);

    expect(await screen.findByRole("heading", { name: `審查 ${RAW_REVIEW.name}` })).toBeTruthy();
    expect(screen.getByText("3 / 3")).toBeTruthy();
    expect(screen.getByText("100,000 / 800,000")).toBeTruthy();
    expect(screen.getByText("d7a4cf7435f5")).toBeTruthy();
    const link = await screen.findByRole("link", { name: /查看 BTC-USDT-SWAP/ });
    expect(link.getAttribute("href")).toBe(`/agents/runs/${RAW_RUN.id}`);

    fill("結論", "reject");
    expect(await screen.findByText("沒有這種結論的 Setup。")).toBeTruthy();
  });

  test("replays a finished review as a free backtest", async () => {
    const fetchMock = stubBackend(ROUTES);
    renderWithProviders(<ReviewPage reviewId={RAW_REVIEW.id} />);
    await screen.findByRole("button", { name: "用這份審查回測" });

    press("用這份審查回測");
    expect(screen.getByRole("alertdialog").textContent).toContain("也不會產生費用");
    press("開始回測");

    await waitFor(() => expect(push).toHaveBeenCalledWith("/backtests/backtest-new"));
    expect(postedBody(fetchMock, BACKTEST_PATHS.backtests)).toEqual({
      name: `${RAW_REVIEW.name}-replay`,
      spec: { ...SPEC, llm_reviews: [{ review_set_id: RAW_REVIEW.id }] },
    });
  });

  test("continues a failed review only after the cost is confirmed", async () => {
    const fetchMock = stubBackend(ROUTES);
    renderWithProviders(<ReviewPage reviewId={RAW_REVIEW_FAILED.id} />);
    await screen.findByRole("button", { name: "接著做完" });

    expect(screen.getByText("超過 max_setups")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "用這份審查回測" })).toBeNull();
    press("接著做完");
    expect(postedBody(fetchMock, RETRY_PATH)).toBeUndefined();
    press("確定繼續");
    await waitFor(() => expect(postedBody(fetchMock, RETRY_PATH)).toBeNull());
  });

  test("describes Ollama retry as local inference without API charges", async () => {
    stubBackend({
      ...ROUTES,
      [AGENT_PATHS.options]: successResponse({
        ...PAID_OPTIONS,
        provider: "ollama",
        model: "qwen3.5:4b",
      }),
    });
    renderWithProviders(<ReviewPage reviewId={RAW_REVIEW_FAILED.id} />);
    await screen.findByRole("button", { name: "接著做完" });
    press("接著做完");
    expect(screen.getByRole("alertdialog").textContent).toContain(
      "會用本機 Ollama 執行 qwen3.5:4b，不會產生 API 費用",
    );
  });
});
