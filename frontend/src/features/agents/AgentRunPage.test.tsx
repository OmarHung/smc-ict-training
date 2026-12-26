// @vitest-environment happy-dom
import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  AGENT_PATHS,
  RAW_OBSERVATION,
  RAW_REVIEW,
  RAW_REVIEW_DETAIL,
  RAW_RUN,
  RAW_RUN_DETAIL,
} from "@/test/agentFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { AgentRunPage } from "./AgentRunPage";

vi.mock("next/link", () => import("@/test/LinkStub"));

afterEach(() => vi.unstubAllGlobals());

describe("AgentRunPage", () => {
  test("shows the conclusion, every report and what the agents looked at", async () => {
    stubBackend({
      [AGENT_PATHS.run(RAW_RUN.id)]: successResponse(RAW_RUN_DETAIL),
      [AGENT_PATHS.review(RAW_REVIEW.id)]: successResponse(RAW_REVIEW_DETAIL),
    });
    renderWithProviders(<AgentRunPage runId={RAW_RUN.id} />);

    const back = await screen.findByRole("link", { name: `返回審查 ${RAW_REVIEW.name}` });
    expect(back.getAttribute("href")).toBe(`/agents/reviews/${RAW_REVIEW.id}`);
    expect(screen.getAllByText("決策 Decision").length).toBeGreaterThan(0);
    expect(screen.getByText(/INVALID_REPORT/)).toBeTruthy();
    expect(screen.getAllByText("NO_RESOLVED_SAMPLES").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Costs exceed the edge（major）").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Net reward to risk").length).toBeGreaterThan(0);
  });

  test("shows the visible conversation only after it is opened", async () => {
    stubBackend({
      [AGENT_PATHS.run(RAW_RUN.id)]: successResponse(RAW_RUN_DETAIL),
      [AGENT_PATHS.review(RAW_REVIEW.id)]: successResponse(RAW_REVIEW_DETAIL),
    });
    renderWithProviders(<AgentRunPage runId={RAW_RUN.id} />);
    const [summary] = await screen.findAllByText("可見的對話（2 則）");

    expect(screen.queryByText("請判斷這個 Setup")).toBeNull();
    const details = summary.closest("details") as HTMLDetailsElement;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    expect(await screen.findByText("請判斷這個 Setup")).toBeTruthy();
    expect(screen.getByText("使用工具：get_setups")).toBeTruthy();
  });

  test("goes back to the observation when the run belongs to one", async () => {
    stubBackend({
      [AGENT_PATHS.run(RAW_RUN.id)]: successResponse(RAW_RUN_DETAIL),
      [AGENT_PATHS.review(RAW_REVIEW.id)]: successResponse({
        ...RAW_REVIEW_DETAIL,
        ...RAW_OBSERVATION,
      }),
    });
    renderWithProviders(<AgentRunPage runId={RAW_RUN.id} />);

    const back = await screen.findByRole("link", { name: `返回旁觀 ${RAW_OBSERVATION.name}` });
    expect(back.getAttribute("href")).toBe(`/agents/observations/${RAW_OBSERVATION.id}`);
  });

  test("says so when the run does not exist", async () => {
    stubBackend({
      [AGENT_PATHS.run("none")]: {
        status: 404,
        body: {
          success: false,
          data: null,
          error: { code: "NOT_FOUND", message: "找不到", details: null },
          meta: null,
        },
      },
    });
    renderWithProviders(<AgentRunPage runId="none" />);

    expect((await screen.findAllByText("找不到這份判斷紀錄。")).length).toBeGreaterThan(0);
  });
});
