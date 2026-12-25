// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  errorResponse,
  FAILED_RUN,
  RETRIED_RUN,
  retryPath,
  SUCCEEDED_RUN,
} from "@/test/analysisFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { ANALYSIS_QUERY_KEYS } from "./useAnalysisRuns";
import { useRetryAnalysis } from "./useRetryAnalysis";

const DISPATCH_FAILED_RESPONSE = errorResponse(503, "DISPATCH_FAILED", "無法派送到背景工作佇列", {
  dispatched: [],
  not_dispatched: [FAILED_RUN.id],
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRetryAnalysis", () => {
  function renderRetryAnalysis() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(ANALYSIS_QUERY_KEYS.runs, [SUCCEEDED_RUN, FAILED_RUN]);
    const { result } = renderHook(() => useRetryAnalysis(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the run as pending again straight away and then asks for the latest list", async () => {
    stubBackend({ [retryPath(FAILED_RUN.id)]: successResponse(RETRIED_RUN, 202) });
    const { queryClient, invalidate, result } = renderRetryAnalysis();

    result.current.mutate(FAILED_RUN.id);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(ANALYSIS_QUERY_KEYS.runs)).toEqual([SUCCEEDED_RUN, RETRIED_RUN]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ANALYSIS_QUERY_KEYS.runs });
  });

  test("keeps the list as it was and reports the backend error when the retry is refused", async () => {
    stubBackend({ [retryPath(FAILED_RUN.id)]: DISPATCH_FAILED_RESPONSE });
    const { queryClient, invalidate, result } = renderRetryAnalysis();

    result.current.mutate(FAILED_RUN.id);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({
      code: "DISPATCH_FAILED",
      status: 503,
      message: "無法派送到背景工作佇列",
    });
    expect(queryClient.getQueryData(ANALYSIS_QUERY_KEYS.runs)).toEqual([SUCCEEDED_RUN, FAILED_RUN]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ANALYSIS_QUERY_KEYS.runs });
  });
});
