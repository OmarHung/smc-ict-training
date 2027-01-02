// @vitest-environment happy-dom
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  countRequests,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import { ACTIVE_DETAIL, challengesPath, modelPath } from "@/test/trainingFixtures";
import type { Challenge, ModelDetail } from "@/types/training";

import { ChallengesCard } from "./ChallengesCard";

const LIST = challengesPath(ACTIVE_DETAIL.id);
const ROLLBACK = `${modelPath(ACTIVE_DETAIL.id)}/rollback`;
const RETRY = "/api/v1/models/challenges/c1/retry";
const OLD = { id: "m-old", name: "tp", version: 1 };

const PASSED: Challenge = {
  id: "c1",
  status: "succeeded",
  stage: "comparing",
  champion: OLD,
  challenger: { id: "m-new", name: "tp", version: 2 },
  is_retraining: true,
  data_until: "2027-06-01T00:00:00Z",
  report: {
    checks: [{ name: "new_samples", passed: true, detail: "有 450 筆" }],
    since: "2027-01-01T00:00:00+00:00",
    attempt: 2,
  },
  passed: true,
  error_message: null,
  created_at: "2027-06-08T00:00:00Z",
};

function renderCard(routes: Record<string, StubResponse>, model: ModelDetail = ACTIVE_DETAIL) {
  const fetchMock = stubBackend(routes);
  renderWithProviders(<ChallengesCard model={model} />);
  return fetchMock;
}

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ChallengesCard", () => {
  test("retrains only after saying that nothing is replaced automatically", async () => {
    const fetchMock = renderCard({ [LIST]: successResponse([]) });
    expect(await screen.findByText("還沒有比較過。")).toBeTruthy();
    const before = countRequests(fetchMock, LIST);

    press("用較新的行情重新訓練並比較");
    expect(screen.getByText(/比較通過也不會自動替換/)).toBeTruthy();
    expect(countRequests(fetchMock, LIST)).toBe(before);
    press("確定重新訓練");

    await waitFor(() => expect(countRequests(fetchMock, LIST)).toBeGreaterThan(before));
    expect(screen.queryByRole("button", { name: /換回/ })).toBeNull();
  });

  test("shows why a comparison passed and how often it was tried", async () => {
    renderCard({
      [LIST]: successResponse([PASSED, { ...PASSED, id: "c2", passed: false, data_until: null }]),
    });

    expect(await screen.findByText("通過，可以替換")).toBeTruthy();
    expect(screen.getByText("沒有通過，不能替換")).toBeTruthy();
    expect(screen.getAllByText("兩個模型都沒看過的樣本")).toHaveLength(2);
    expect(screen.getAllByText(/第 2 次比較/)).toHaveLength(2);
    expect(screen.getByText(/行情到 2027-06-01/)).toBeTruthy();
  });

  test("offers no second retraining while one is running", async () => {
    const running = { status: "running", stage: "training", passed: null, report: null } as const;
    renderCard({
      [LIST]: successResponse([{ ...PASSED, ...running, challenger: null, champion: null }]),
    });

    expect(await screen.findByText(/重新訓練$/)).toBeTruthy();
    expect(screen.getByText(/重新訓練的模型 對 原本的模型/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "用較新的行情重新訓練並比較" })).toBeNull();
  });

  test("a failed one says why and can be run again", async () => {
    const failed = { status: "failed", stage: null, passed: null, report: null } as const;
    const fetchMock = renderCard({
      [LIST]: successResponse([{ ...PASSED, ...failed, error_message: "K 線不足" }]),
      [RETRY]: BACKEND_UNREACHABLE_RESPONSE,
    });
    expect(await screen.findByText("K 線不足")).toBeTruthy();

    press("重新執行");

    expect(await screen.findByText("沒有送出")).toBeTruthy();
    expect(countRequests(fetchMock, RETRY)).toBe(1);
  });

  test("puts the previous model back after a confirmation", async () => {
    const fetchMock = renderCard(
      { [LIST]: successResponse([]), [ROLLBACK]: successResponse(ACTIVE_DETAIL) },
      { ...ACTIVE_DETAIL, rollback_target: OLD },
    );
    await screen.findByText("還沒有比較過。");

    press("換回 tp v1");
    expect(countRequests(fetchMock, ROLLBACK)).toBe(0);
    press("確定換回");

    await waitFor(() => expect(countRequests(fetchMock, ROLLBACK)).toBe(1));
  });

  test("explains when the comparisons cannot be loaded", async () => {
    renderCard({ [LIST]: BACKEND_UNREACHABLE_RESPONSE });
    expect(await screen.findByText("無法取得模型的比較")).toBeTruthy();
  });
});
