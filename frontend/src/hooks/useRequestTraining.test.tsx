// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import { PENDING_JOB, SUCCEEDED_JOB, TRAINING_PATHS } from "@/test/trainingFixtures";
import type { TrainingJobRequest } from "@/types/training";

import { useRequestTraining } from "./useRequestTraining";
import { TRAINING_QUERY_KEYS } from "./useTraining";

const REQUEST: TrainingJobRequest = {
  name: "expected-r-rf",
  dataset_version_id: PENDING_JOB.dataset.id,
  spec: { task: "regression", algorithm: "random_forest", use_sample_weight: true },
};

const UNAVAILABLE_MESSAGE = "這個環境沒有安裝 xgboost";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRequestTraining", () => {
  function renderRequestTraining() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(TRAINING_QUERY_KEYS.jobs, [SUCCEEDED_JOB]);
    const { result } = renderHook(() => useRequestTraining(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the created job in the list straight away and then asks for the latest", async () => {
    stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });
    const { queryClient, invalidate, result } = renderRequestTraining();

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual(PENDING_JOB);
    expect(queryClient.getQueryData(TRAINING_QUERY_KEYS.jobs)).toEqual([PENDING_JOB, SUCCEEDED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: TRAINING_QUERY_KEYS.jobs });
  });

  test("keeps the list as it was and reports the backend error when the request is refused", async () => {
    stubBackend({
      [TRAINING_PATHS.jobs]: errorResponse(422, "ALGORITHM_UNAVAILABLE", UNAVAILABLE_MESSAGE),
    });
    const { queryClient, invalidate, result } = renderRequestTraining();

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({
      code: "ALGORITHM_UNAVAILABLE",
      status: 422,
      message: UNAVAILABLE_MESSAGE,
    });
    expect(queryClient.getQueryData(TRAINING_QUERY_KEYS.jobs)).toEqual([SUCCEEDED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: TRAINING_QUERY_KEYS.jobs });
  });
});
