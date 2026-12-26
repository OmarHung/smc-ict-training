// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ALREADY_SUCCEEDED_RESPONSE,
  backtestRetryPath,
  FAILED_JOB,
  RETRIED_JOB,
  RULE_JOB,
  TOO_MANY_ACTIVE_RESPONSE,
} from "@/test/backtestFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { BACKTEST_QUERY_KEYS } from "./useBacktests";
import { useRetryBacktest } from "./useRetryBacktest";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRetryBacktest", () => {
  function renderRetryBacktest() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(BACKTEST_QUERY_KEYS.jobs, [RULE_JOB, FAILED_JOB]);
    const { result } = renderHook(() => useRetryBacktest(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the backtest as pending again straight away and then asks for the latest", async () => {
    stubBackend({ [backtestRetryPath(FAILED_JOB.id)]: successResponse(RETRIED_JOB, 202) });
    const { queryClient, invalidate, result } = renderRetryBacktest();

    result.current.mutate(FAILED_JOB.id);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(BACKTEST_QUERY_KEYS.jobs)).toEqual([RULE_JOB, RETRIED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: BACKTEST_QUERY_KEYS.jobs });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: BACKTEST_QUERY_KEYS.detail(FAILED_JOB.id),
    });
  });

  test("keeps the list as it was and reports the backend error when the retry is refused", async () => {
    stubBackend({ [backtestRetryPath(RULE_JOB.id)]: ALREADY_SUCCEEDED_RESPONSE });
    const { queryClient, invalidate, result } = renderRetryBacktest();

    result.current.mutate(RULE_JOB.id);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({ code: "BACKTEST_ALREADY_SUCCEEDED", status: 409 });
    expect(queryClient.getQueryData(BACKTEST_QUERY_KEYS.jobs)).toEqual([RULE_JOB, FAILED_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: BACKTEST_QUERY_KEYS.jobs });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: BACKTEST_QUERY_KEYS.detail(RULE_JOB.id) });
  });

  test("reports that the queue is full when too many backtests are in progress", async () => {
    stubBackend({ [backtestRetryPath(FAILED_JOB.id)]: TOO_MANY_ACTIVE_RESPONSE });
    const { queryClient, result } = renderRetryBacktest();

    result.current.mutate(FAILED_JOB.id);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({
      code: "TOO_MANY_ACTIVE_BACKTESTS",
      status: 429,
      message: "等待中與執行中的回測已經有 20 個（上限 20 個）：請等它們完成再建立新的回測",
    });
    expect(queryClient.getQueryData(BACKTEST_QUERY_KEYS.jobs)).toEqual([RULE_JOB, FAILED_JOB]);
  });
});
