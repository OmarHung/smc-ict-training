// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { createQueryTestContext } from "@/test/renderWithProviders";
import { BACKEND_UNREACHABLE_RESPONSE, countRequests, stubBackend, successResponse } from "@/test/stubBackend";
import {
  CLASSIFICATION_MODEL_ID,
  FAILED_JOB,
  PENDING_JOB,
  RUNNING_JOB,
  SUCCEEDED_JOB,
  TRAINING_JOBS,
  TRAINING_OPTIONS,
  TRAINING_PATHS,
} from "@/test/trainingFixtures";

import {
  getTrainingRefetchInterval,
  hasActiveTrainingJobs,
  TRAINING_ACTIVE_POLL_INTERVAL_MS,
  TRAINING_QUERY_KEYS,
  TRAINING_REFRESH_INTERVAL_MS,
  TRAINING_RETRY_INTERVAL_MS,
  useRefreshWhenTrainingSettles,
  useTrainingJobs,
  useTrainingOptions,
} from "./useTraining";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("hasActiveTrainingJobs", () => {
  test.each([
    ["a running job", [SUCCEEDED_JOB, RUNNING_JOB]],
    ["a pending job", [PENDING_JOB]],
  ])("is true when the list has %s", (_label, jobs) => {
    expect(hasActiveTrainingJobs(jobs)).toBe(true);
  });

  test.each([
    ["every job has finished", [SUCCEEDED_JOB, FAILED_JOB]],
    ["the list is empty", []],
    ["the list has not loaded yet", undefined],
  ])("is false when %s", (_label, jobs) => {
    expect(hasActiveTrainingJobs(jobs)).toBe(false);
  });
});

describe("getTrainingRefetchInterval", () => {
  test("polls every two seconds while a job is pending or running", () => {
    expect(getTrainingRefetchInterval([RUNNING_JOB], false)).toBe(TRAINING_ACTIVE_POLL_INTERVAL_MS);
    expect(TRAINING_ACTIVE_POLL_INTERVAL_MS).toBe(2_000);
  });

  test("goes back to once a minute when every job has finished", () => {
    expect(getTrainingRefetchInterval(TRAINING_JOBS, false)).toBe(TRAINING_REFRESH_INTERVAL_MS);
  });

  test("uses the retry interval after a failed request, even with jobs in progress", () => {
    expect(getTrainingRefetchInterval([RUNNING_JOB], true)).toBe(TRAINING_RETRY_INTERVAL_MS);
  });
});

describe("TRAINING_QUERY_KEYS", () => {
  test("keeps every query of the page under the prefix the refresh button invalidates", () => {
    const keys = [
      TRAINING_QUERY_KEYS.options,
      TRAINING_QUERY_KEYS.jobs,
      TRAINING_QUERY_KEYS.models({}),
      TRAINING_QUERY_KEYS.model(CLASSIFICATION_MODEL_ID),
      TRAINING_QUERY_KEYS.metrics(CLASSIFICATION_MODEL_ID),
      TRAINING_QUERY_KEYS.predictions(CLASSIFICATION_MODEL_ID, { limit: 25, offset: 0 }),
    ];

    for (const key of keys) {
      expect(key.slice(0, TRAINING_QUERY_KEYS.all.length)).toEqual(TRAINING_QUERY_KEYS.all);
    }
  });

  test("keeps every filtered model list under the prefix that refreshes all of them", () => {
    const filtered = TRAINING_QUERY_KEYS.models({ task: "regression" });

    expect(filtered.slice(0, TRAINING_QUERY_KEYS.modelLists.length)).toEqual(
      TRAINING_QUERY_KEYS.modelLists,
    );
    expect(filtered).not.toEqual(TRAINING_QUERY_KEYS.models({ isActive: true }));
  });

  test("keeps every model detail under the prefix that refreshes all of them", () => {
    const detail = TRAINING_QUERY_KEYS.model(CLASSIFICATION_MODEL_ID);

    expect(detail.slice(0, TRAINING_QUERY_KEYS.modelDetails.length)).toEqual(
      TRAINING_QUERY_KEYS.modelDetails,
    );
  });

  test("gives every page and every split of the predictions its own entry", () => {
    const first = TRAINING_QUERY_KEYS.predictions(CLASSIFICATION_MODEL_ID, { limit: 25, offset: 0 });
    const second = TRAINING_QUERY_KEYS.predictions(CLASSIFICATION_MODEL_ID, {
      limit: 25,
      offset: 25,
    });

    expect(first).not.toEqual(second);
  });
});

describe("useTrainingOptions", () => {
  test("reads the selectable algorithms and limits from the backend", async () => {
    stubBackend({ [TRAINING_PATHS.options]: successResponse(TRAINING_OPTIONS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useTrainingOptions(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(TRAINING_OPTIONS));
  });
});

describe("useTrainingJobs", () => {
  test("reads the list of training jobs from the backend", async () => {
    stubBackend({ [TRAINING_PATHS.jobs]: successResponse(TRAINING_JOBS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useTrainingJobs(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(TRAINING_JOBS));
  });

  test("reports an unreachable backend once, without retrying", async () => {
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: BACKEND_UNREACHABLE_RESPONSE });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useTrainingJobs(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "BACKEND_UNREACHABLE" });
    expect(countRequests(fetchMock, TRAINING_PATHS.jobs)).toBe(1);
  });
});

describe("useRefreshWhenTrainingSettles", () => {
  function renderSettleHook(isTrainingActive: boolean) {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const hook = renderHook(({ isActive }) => useRefreshWhenTrainingSettles(isActive), {
      initialProps: { isActive: isTrainingActive },
      wrapper,
    });
    const invalidatedKeys = () => invalidate.mock.calls.map(([filters]) => filters?.queryKey);

    return { ...hook, invalidatedKeys };
  }

  test("refreshes every model list and open model detail once the last training finishes", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(true);

    rerender({ isActive: false });

    // 明細也要重新取得：同一個資料集多了一個模型，其他模型的「測試集已重複使用幾次」會變
    expect(invalidatedKeys()).toEqual([
      TRAINING_QUERY_KEYS.modelLists,
      TRAINING_QUERY_KEYS.modelDetails,
    ]);
  });

  test("does nothing while no training has been in progress", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: false });

    expect(invalidatedKeys()).toEqual([]);
  });
});
