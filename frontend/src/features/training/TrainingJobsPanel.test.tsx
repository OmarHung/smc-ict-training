// @vitest-environment happy-dom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { ResourceView } from "@/lib/resourceView";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import {
  ALREADY_SUCCEEDED_RESPONSE,
  CLASSIFICATION_MODEL_ID,
  FAILED_JOB,
  jobRetryPath,
  PENDING_JOB,
  RETRIED_JOB,
  RUNNING_JOB,
  SUCCEEDED_JOB,
  TRAINING_JOBS,
  TRAINING_PATHS,
} from "@/test/trainingFixtures";
import type { TrainingJob } from "@/types/training";

import { TrainingJobsPanel } from "./TrainingJobsPanel";

type PanelOptions = {
  view?: ResourceView<readonly TrainingJob[]>;
  isPolling?: boolean;
  selectedModelId?: string | null;
  onSelectModel?: (modelId: string) => void;
  onRetry?: () => void;
};

function ready(jobs: readonly TrainingJob[]): ResourceView<readonly TrainingJob[]> {
  return { kind: "ready", data: jobs, refreshError: null };
}

function renderPanel({
  view = ready(TRAINING_JOBS),
  isPolling = false,
  selectedModelId = null,
  onSelectModel = vi.fn(),
  onRetry = vi.fn(),
}: PanelOptions = {}) {
  renderWithProviders(
    <TrainingJobsPanel
      isPolling={isPolling}
      onRetry={onRetry}
      onSelectModel={onSelectModel}
      selectedModelId={selectedModelId}
      view={view}
    />,
  );
}

function rowOf(name: string): HTMLElement {
  const row = screen.getByText(name).closest("tr");
  if (row === null) {
    throw new Error(`找不到 ${name} 的那一列`);
  }
  return row;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("TrainingJobsPanel", () => {
  test("lists each job with its model, dataset, status and attempts", () => {
    renderPanel({ view: ready([SUCCEEDED_JOB]) });

    const cells = within(rowOf("setup-outcome-rf"))
      .getAllByRole("cell")
      .map((cell) => cell.textContent);
    expect(cells.slice(0, 5)).toEqual([
      "2026-12-26 00:52:58 UTC",
      "setup-outcome-rf分類 Classification · Random Forest",
      "btc-eth-2026 v2",
      "完成",
      "1",
    ]);
  });

  test("shows the stage a running job has reached", () => {
    renderPanel({ view: ready([RUNNING_JOB]) });

    const status = within(rowOf("expected-r-rf")).getAllByRole("cell")[3];
    expect(status.textContent).toBe("執行中階段：訓練模型 Training");
  });

  test("shows no stage for a job that has none", () => {
    renderPanel({ view: ready([PENDING_JOB]) });

    expect(screen.queryByText(/階段：/)).toBeNull();
  });

  test("shows where a failed job stopped and the error the backend recorded", () => {
    renderPanel({ view: ready([FAILED_JOB]) });

    expect(within(rowOf("expected-r-rf")).getAllByRole("cell")[3].textContent).toBe(
      "失敗階段：讀取資料 Loading",
    );
    expect(screen.getByText("訓練集有成交的樣本只有 31 筆（至少要 50 筆）")).toBeTruthy();
  });

  test("lets a succeeded job jump to its model, and marks the one being viewed", async () => {
    const user = userEvent.setup();
    const onSelectModel = vi.fn();
    renderPanel({ view: ready([SUCCEEDED_JOB]), onSelectModel });

    await user.click(screen.getByRole("button", { name: "檢視模型" }));

    expect(onSelectModel).toHaveBeenCalledWith(CLASSIFICATION_MODEL_ID);
  });

  test("marks the job whose model is being viewed", () => {
    renderPanel({ view: ready([SUCCEEDED_JOB]), selectedModelId: CLASSIFICATION_MODEL_ID });

    const button = screen.getByRole("button", { name: "檢視中" });
    expect(button.getAttribute("aria-pressed")).toBe("true");
  });

  test("offers no model link and no retry where they do not apply", () => {
    renderPanel({ view: ready(TRAINING_JOBS) });

    expect(within(rowOf("setup-outcome-rf")).queryByRole("button", { name: "重新執行" })).toBeNull();
    expect(within(rowOf("expected-r-rf")).queryByRole("button", { name: "檢視模型" })).toBeNull();
  });

  test("calls the retry of a job that is still waiting a redispatch", () => {
    renderPanel({ view: ready([PENDING_JOB]) });

    expect(screen.getByRole("button", { name: "重新派送" })).toBeTruthy();
  });

  test("reruns a failed job through the backend", async () => {
    const user = userEvent.setup();
    const fetchMock = stubBackend({
      [jobRetryPath(FAILED_JOB.id)]: successResponse(RETRIED_JOB, 202),
      [TRAINING_PATHS.jobs]: successResponse([RETRIED_JOB]),
    });
    renderPanel({ view: ready([FAILED_JOB]) });

    await user.click(screen.getByRole("button", { name: "重新執行" }));

    const retry = fetchMock.mock.calls.find(([path]) => path === jobRetryPath(FAILED_JOB.id));
    expect(retry?.[1]?.method).toBe("POST");
  });

  test("shows the reason under the row when the backend refuses the retry", async () => {
    const user = userEvent.setup();
    const stale = { ...SUCCEEDED_JOB, status: "running" as const, model_id: null };
    stubBackend({
      [jobRetryPath(stale.id)]: ALREADY_SUCCEEDED_RESPONSE,
      [TRAINING_PATHS.jobs]: successResponse([SUCCEEDED_JOB]),
    });
    renderPanel({ view: ready([stale]) });

    await user.click(screen.getByRole("button", { name: "重新派送" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("重新執行失敗");
    expect(alert.textContent).toContain("TRAINING_ALREADY_SUCCEEDED · HTTP 409");
  });

  test("says the list is refreshing by itself while a job is in progress", () => {
    renderPanel({ view: ready([RUNNING_JOB]), isPolling: true });

    expect(screen.getByText("自動更新中")).toBeTruthy();
  });

  test("shows how many jobs are listed when nothing is in progress", () => {
    renderPanel();

    expect(screen.getByText(/最近/).textContent).toBe("最近 2 個工作");
  });

  test("shows placeholders and no values while loading", () => {
    renderPanel({ view: { kind: "loading" } });

    expect(screen.getByRole("region", { name: "訓練工作 Training Jobs" }).getAttribute("aria-busy")).toBe(
      "true",
    );
    expect(screen.queryByText("完成")).toBeNull();
  });

  test("says the jobs could not be loaded and offers a retry", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    renderPanel({
      view: { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null },
      onRetry,
    });

    await user.click(screen.getByRole("button", { name: "重試" }));

    expect(screen.getByText("無法取得訓練工作")).toBeTruthy();
    expect(onRetry).toHaveBeenCalledOnce();
  });

  test("says so when there are no jobs yet", () => {
    renderPanel({ view: ready([]) });

    expect(screen.getByText("還沒有任何訓練工作。用「建立訓練工作」表單開始第一個。")).toBeTruthy();
  });

  test("folds the older jobs away until asked for", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 10 }, (_, index) => ({
      ...SUCCEEDED_JOB,
      id: `job-${index}`,
      name: `model-${index}`,
    }));
    renderPanel({ view: ready(many) });
    expect(screen.queryByText("model-9")).toBeNull();

    await user.click(screen.getByRole("button", { name: "顯示全部 10 筆" }));

    expect(screen.getByText("model-9")).toBeTruthy();
  });
});
