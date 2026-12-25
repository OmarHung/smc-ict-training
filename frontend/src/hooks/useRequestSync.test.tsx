// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { MARKET_PATHS, RUNNING_JOB, SUCCEEDED_JOB } from "@/test/marketFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { SyncJob, SyncRequest } from "@/types/market";

import { MARKET_QUERY_KEYS } from "./useMarketData";
import { mergeCreatedJobs, useRequestSync } from "./useRequestSync";

const REQUEST: SyncRequest = {
  exchange: "okx",
  symbols: ["BTC-USDT-SWAP"],
  timeframes: ["1H"],
  data_types: ["candles"],
  mode: "incremental",
};

const DISPATCH_FAILED_RESPONSE = {
  status: 503,
  body: {
    success: false,
    data: null,
    error: {
      code: "DISPATCH_FAILED",
      message: "1 個同步工作無法派送到背景工作佇列（請確認 Redis 與 worker 狀態）",
      details: null,
    },
    meta: null,
  },
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("mergeCreatedJobs", () => {
  test("puts the new jobs in front of the ones already listed", () => {
    expect(mergeCreatedJobs([SUCCEEDED_JOB], [RUNNING_JOB])).toEqual([RUNNING_JOB, SUCCEEDED_JOB]);
  });

  test("replaces a listed job with the newer copy instead of listing it twice", () => {
    const finished: SyncJob = { ...RUNNING_JOB, status: "succeeded" };

    expect(mergeCreatedJobs([RUNNING_JOB, SUCCEEDED_JOB], [finished])).toEqual([
      finished,
      SUCCEEDED_JOB,
    ]);
  });

  test("starts the list when it has not loaded yet", () => {
    expect(mergeCreatedJobs(undefined, [RUNNING_JOB])).toEqual([RUNNING_JOB]);
  });

  test("leaves the current list untouched", () => {
    const current = [SUCCEEDED_JOB];

    mergeCreatedJobs(current, [RUNNING_JOB]);

    expect(current).toEqual([SUCCEEDED_JOB]);
  });
});

describe("useRequestSync", () => {
  function renderRequestSync() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const { result } = renderHook(() => useRequestSync(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the created jobs in the list straight away and then asks for the latest", async () => {
    stubBackend({ [MARKET_PATHS.sync]: successResponse([RUNNING_JOB], 202) });
    const { queryClient, invalidate, result } = renderRequestSync();
    queryClient.setQueryData(MARKET_QUERY_KEYS.syncJobs, [SUCCEEDED_JOB]);

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([RUNNING_JOB]);
    expect(queryClient.getQueryData(MARKET_QUERY_KEYS.syncJobs)).toEqual([
      RUNNING_JOB,
      SUCCEEDED_JOB,
    ]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: MARKET_QUERY_KEYS.syncJobs });
  });

  test("still refreshes the list when dispatch fails, because the jobs were created", async () => {
    stubBackend({ [MARKET_PATHS.sync]: DISPATCH_FAILED_RESPONSE });
    const { queryClient, invalidate, result } = renderRequestSync();
    queryClient.setQueryData(MARKET_QUERY_KEYS.syncJobs, [SUCCEEDED_JOB]);

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({ code: "DISPATCH_FAILED", status: 503 });
    expect(queryClient.getQueryData(MARKET_QUERY_KEYS.syncJobs)).toEqual([SUCCEEDED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: MARKET_QUERY_KEYS.syncJobs });
  });
});
