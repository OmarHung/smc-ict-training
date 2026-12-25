// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ANALYSIS_PATHS,
  errorResponse,
  PENDING_RUN,
  SUCCEEDED_RUN,
} from "@/test/analysisFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { AnalysisRequest } from "@/types/analysis";

import { ANALYSIS_QUERY_KEYS } from "./useAnalysisRuns";
import { useRequestAnalysis } from "./useRequestAnalysis";

const REQUEST: AnalysisRequest = { exchange: "okx", symbol: "BTC-USDT-SWAP", timeframes: ["4H"] };

const NO_CANDLES_RESPONSE = errorResponse(
  422,
  "NO_CANDLES",
  "BTC-USDT-SWAP 4H 在指定範圍內沒有已收盤的 K 線",
);

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRequestAnalysis", () => {
  function renderRequestAnalysis() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useRequestAnalysis(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the created runs in the list straight away and then asks for the latest", async () => {
    stubBackend({ [ANALYSIS_PATHS.run]: successResponse([PENDING_RUN], 202) });
    const { queryClient, invalidate, result } = renderRequestAnalysis();
    queryClient.setQueryData(ANALYSIS_QUERY_KEYS.runs, [SUCCEEDED_RUN]);

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([PENDING_RUN]);
    expect(queryClient.getQueryData(ANALYSIS_QUERY_KEYS.runs)).toEqual([
      PENDING_RUN,
      SUCCEEDED_RUN,
    ]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ANALYSIS_QUERY_KEYS.runs });
  });

  test("keeps the list as it was and reports the backend error when the request is refused", async () => {
    stubBackend({ [ANALYSIS_PATHS.run]: NO_CANDLES_RESPONSE });
    const { queryClient, invalidate, result } = renderRequestAnalysis();
    queryClient.setQueryData(ANALYSIS_QUERY_KEYS.runs, [SUCCEEDED_RUN]);

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({
      code: "NO_CANDLES",
      status: 422,
      message: "BTC-USDT-SWAP 4H 在指定範圍內沒有已收盤的 K 線",
    });
    expect(queryClient.getQueryData(ANALYSIS_QUERY_KEYS.runs)).toEqual([SUCCEEDED_RUN]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ANALYSIS_QUERY_KEYS.runs });
  });
});
