// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  AGENT_PATHS,
  PAID_OPTIONS,
  RAW_OBSERVATION,
  RAW_OBSERVATION_DETAIL,
  RAW_RUN,
  RAW_TRADING,
} from "@/test/agentFixtures";
import { postedBody, press } from "@/test/formActions";
import { paperSessionPath, RAW_RUNNING_DETAIL, RUNNING_ID } from "@/test/paperFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { ObservationPage } from "./ObservationPage";

vi.mock("next/link", () => import("@/test/LinkStub"));

const PATH = AGENT_PATHS.observation(RAW_OBSERVATION.id);

function renderPage(detail: object) {
  const fetchMock = stubBackend({
    [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
    [PATH]: successResponse(detail),
    [`${PATH}/stop`]: successResponse({ ...RAW_OBSERVATION, status: "stopped" }),
    [`${PATH}/resume`]: successResponse(RAW_OBSERVATION),
    [AGENT_PATHS.runs(RAW_OBSERVATION.id)]: successResponse([RAW_RUN]),
    [paperSessionPath(RUNNING_ID)]: successResponse(RAW_RUNNING_DETAIL),
  });
  renderWithProviders(<ObservationPage observationId={RAW_OBSERVATION.id} />);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("ObservationPage", () => {
  test("stops an active observation after a confirmation", async () => {
    const fetchMock = renderPage(RAW_OBSERVATION_DETAIL);
    await screen.findByRole("button", { name: "停止旁觀" });

    expect(screen.getByText("樣本還不夠，不下結論")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "恢復旁觀" })).toBeNull();
    press("停止旁觀");
    expect(postedBody(fetchMock, `${PATH}/stop`)).toBeUndefined();
    press("確定停止");
    await waitFor(() => expect(postedBody(fetchMock, `${PATH}/stop`)).toBeNull());
  });

  test("resumes a failed observation and shows the comparison it has so far", async () => {
    const fetchMock = renderPage({
      ...RAW_OBSERVATION_DETAIL,
      status: "failed",
      error_message: "LLM 連續失敗",
      trading: { ...RAW_TRADING, reviews: RAW_TRADING.reviews.slice(0, 1) },
    });
    await screen.findByRole("button", { name: "恢復旁觀" });

    expect(screen.getByText("LLM 連續失敗")).toBeTruthy();
    expect(screen.getByText("比較好")).toBeTruthy();
    press("恢復旁觀");
    press("確定恢復");
    await waitFor(() => expect(postedBody(fetchMock, `${PATH}/resume`)).toBeNull());
  });

  test("offers nothing on a stopped observation", async () => {
    renderPage({ ...RAW_OBSERVATION_DETAIL, status: "stopped" });

    await screen.findByRole("heading", { level: 1, name: new RegExp(RAW_OBSERVATION.name) });
    expect(screen.queryByRole("button", { name: "停止旁觀" })).toBeNull();
    expect(screen.queryByRole("button", { name: "恢復旁觀" })).toBeNull();
  });
});
