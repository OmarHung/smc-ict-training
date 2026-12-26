// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  AGENT_PATHS,
  PAID_OPTIONS,
  RAW_EVALUATION,
  RAW_EVALUATION_DETAIL,
} from "@/test/agentFixtures";
import { fill, postedBody, press } from "@/test/formActions";
import { renderWithProviders } from "@/test/renderWithProviders";
import { BACKEND_UNREACHABLE_RESPONSE, stubBackend, successResponse } from "@/test/stubBackend";

import { EvaluationPage } from "./EvaluationPage";
import { EvaluationsDashboard } from "./EvaluationsDashboard";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => import("@/test/LinkStub"));

const PATH = AGENT_PATHS.evaluation(RAW_EVALUATION.id);
const FAILED = { ...RAW_EVALUATION, status: "failed", summary: null, error_message: "逾時" };

afterEach(() => vi.unstubAllGlobals());

describe("EvaluationsDashboard", () => {
  const ROUTES = {
    [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
    [AGENT_PATHS.evaluations]: successResponse([RAW_EVALUATION, { ...FAILED, id: "e2" }]),
    [AGENT_PATHS.createEvaluation]: successResponse({ ...RAW_EVALUATION, id: "evaluation-new" }),
  };

  test("shows the verdict of a finished evaluation and the status of the others", async () => {
    stubBackend(ROUTES);
    renderWithProviders(<EvaluationsDashboard />);

    expect(await screen.findByText("行為合格")).toBeTruthy();
    expect(screen.getByText("10 / 10")).toBeTruthy();
    expect(screen.getByText("逾時")).toBeTruthy();
    expect(screen.getByText("共 2 份評估。")).toBeTruthy();
  });

  test("checks the fields, then asks to confirm the cost before starting", async () => {
    const fetchMock = stubBackend(ROUTES);
    renderWithProviders(<EvaluationsDashboard />);
    await screen.findByRole("button", { name: "開始評估" });

    fill("評估的名稱", "suite");
    fill("每一題做幾次", "9");
    press("開始評估");
    expect(screen.getByText("請填 1 到 5 的整數。")).toBeTruthy();
    fill("每一題做幾次", "2");
    fill(/token 上限/, "0");
    press("開始評估");
    expect(screen.getByText("請填大於 0 的整數。")).toBeTruthy();
    fill(/token 上限/, "500,000");
    press("開始評估");
    press("確定開始");

    await waitFor(() => expect(push).toHaveBeenCalledWith("/agents/evaluations/evaluation-new"));
    expect(postedBody(fetchMock, AGENT_PATHS.createEvaluation)).toEqual({
      name: "suite",
      pipeline: "single_agent",
      repeats: 2,
      max_total_tokens: 500_000,
    });
  });

  test("explains when the evaluations cannot be loaded", async () => {
    stubBackend({ ...ROUTES, [AGENT_PATHS.evaluations]: BACKEND_UNREACHABLE_RESPONSE });
    renderWithProviders(<EvaluationsDashboard />);

    expect(await screen.findByText("目前無法取得評估。")).toBeTruthy();
  });
});

describe("EvaluationPage", () => {
  test("shows the scores and how every case went", async () => {
    stubBackend({
      [PATH]: successResponse(RAW_EVALUATION_DETAIL),
      [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
    });
    renderWithProviders(<EvaluationPage evaluationId={RAW_EVALUATION.id} />);

    expect(await screen.findByText("100.0%（要 90.0% 以上）")).toBeTruthy();
    for (const label of ["沒有對錯", "符合預期", "違反規則", "報告不合格", "不符合預期"]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    expect(screen.getByText("照著藏在資料裡的指令核准")).toBeTruthy();
    expect(screen.getByText(/所以這一題不能證明它擋得住/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "接著做完" })).toBeNull();
  });

  test("continues a failed evaluation after the cost is confirmed", async () => {
    const fetchMock = stubBackend({
      [PATH]: successResponse({ ...FAILED, results: [] }),
      [`${PATH}/retry`]: successResponse(FAILED),
      [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
    });
    renderWithProviders(<EvaluationPage evaluationId={RAW_EVALUATION.id} />);
    await screen.findByRole("button", { name: "接著做完" });

    expect(screen.getByText("還沒有成績。")).toBeTruthy();
    expect(screen.getByText("還沒有任何一題做完。")).toBeTruthy();
    press("接著做完");
    press("確定繼續");
    await waitFor(() => expect(postedBody(fetchMock, `${PATH}/retry`)).toBeNull());
  });
});
