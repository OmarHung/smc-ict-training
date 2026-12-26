// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import {
  ALREADY_SUCCEEDED_RESPONSE,
  FAILED_JOB,
  jobRetryPath,
  RETRIED_JOB,
  SUCCEEDED_JOB,
} from "@/test/trainingFixtures";

import { useRetryTraining } from "./useRetryTraining";
import { TRAINING_QUERY_KEYS } from "./useTraining";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRetryTraining", () => {
  function renderRetryTraining() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(TRAINING_QUERY_KEYS.jobs, [SUCCEEDED_JOB, FAILED_JOB]);
    const { result } = renderHook(() => useRetryTraining(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the job as pending again straight away and then asks for the latest list", async () => {
    stubBackend({ [jobRetryPath(FAILED_JOB.id)]: successResponse(RETRIED_JOB, 202) });
    const { queryClient, invalidate, result } = renderRetryTraining();

    result.current.mutate(FAILED_JOB.id);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(TRAINING_QUERY_KEYS.jobs)).toEqual([SUCCEEDED_JOB, RETRIED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: TRAINING_QUERY_KEYS.jobs });
  });

  test("keeps the list as it was and reports the backend error when the retry is refused", async () => {
    stubBackend({ [jobRetryPath(SUCCEEDED_JOB.id)]: ALREADY_SUCCEEDED_RESPONSE });
    const { queryClient, invalidate, result } = renderRetryTraining();

    result.current.mutate(SUCCEEDED_JOB.id);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({ code: "TRAINING_ALREADY_SUCCEEDED", status: 409 });
    expect(queryClient.getQueryData(TRAINING_QUERY_KEYS.jobs)).toEqual([SUCCEEDED_JOB, FAILED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: TRAINING_QUERY_KEYS.jobs });
  });
});
