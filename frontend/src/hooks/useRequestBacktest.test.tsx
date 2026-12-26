// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  BACKTEST_PATHS,
  MODEL_NOT_USABLE_RESPONSE,
  PENDING_JOB,
  RULE_JOB,
  TOO_MANY_ACTIVE_RESPONSE,
} from "@/test/backtestFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { BacktestRequest } from "@/types/backtest";

import { BACKTEST_QUERY_KEYS } from "./useBacktests";
import { useRequestBacktest } from "./useRequestBacktest";

const REQUEST: BacktestRequest = {
  name: "rule-2026-pending",
  spec: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
    start: "2026-01-15T00:00:00Z",
    end: "2026-12-25T00:00:00Z",
    definitions: ["silver_bullet_5m"],
    execution: {
      timeframe: "5m",
      entry_order: "limit",
      maker_fee_pct: 0.02,
      taker_fee_pct: 0.05,
      slippage_pct: 0.02,
      spread_pct: 0.01,
    },
    account: {
      initial_equity: 10000,
      leverage: 3,
      sizing: { method: "fixed_fractional", risk_pct: 1 },
    },
    risk: {
      max_leverage: 5,
      max_daily_loss_pct: 3,
      max_drawdown_pct: 20,
      max_open_positions: 3,
      max_total_exposure_pct: 300,
      max_consecutive_losses: 4,
    },
  },
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRequestBacktest", () => {
  function renderRequestBacktest() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(BACKTEST_QUERY_KEYS.jobs, [RULE_JOB]);
    const { result } = renderHook(() => useRequestBacktest(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the created backtest in the list straight away and then asks for the latest", async () => {
    stubBackend({ [BACKTEST_PATHS.backtests]: successResponse(PENDING_JOB, 202) });
    const { queryClient, invalidate, result } = renderRequestBacktest();

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual(PENDING_JOB);
    expect(queryClient.getQueryData(BACKTEST_QUERY_KEYS.jobs)).toEqual([PENDING_JOB, RULE_JOB]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: BACKTEST_QUERY_KEYS.jobs });
  });

  test.each([
    ["the model cannot be used with these settings", MODEL_NOT_USABLE_RESPONSE, "MODEL_NOT_USABLE", 422],
    ["too many backtests are in progress", TOO_MANY_ACTIVE_RESPONSE, "TOO_MANY_ACTIVE_BACKTESTS", 429],
  ])(
    "keeps the list as it was and reports the backend error when %s",
    async (_label, response, code, status) => {
      stubBackend({ [BACKTEST_PATHS.backtests]: response });
      const { queryClient, invalidate, result } = renderRequestBacktest();

      result.current.mutate(REQUEST);
      await waitFor(() => expect(result.current.isError).toBe(true));

      expect(result.current.error).toMatchObject({ code, status });
      expect(queryClient.getQueryData(BACKTEST_QUERY_KEYS.jobs)).toEqual([RULE_JOB]);
      expect(invalidate).toHaveBeenCalledWith({ queryKey: BACKTEST_QUERY_KEYS.jobs });
    },
  );
});
