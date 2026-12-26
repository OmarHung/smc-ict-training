// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ALREADY_RUNNING_RESPONSE,
  commandResponse,
  NEW_SESSION,
  PAPER_PATHS,
  PAPER_VALIDATION_RESPONSE,
  STOPPED_SESSION,
  TOO_MANY_SESSIONS_RESPONSE,
} from "@/test/paperFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend } from "@/test/stubBackend";
import type { PaperStartRequest } from "@/types/paperTrading";

import { PAPER_QUERY_KEYS } from "./usePaperTrading";
import { useStartPaperTrading } from "./useStartPaperTrading";

const REQUEST: PaperStartRequest = {
  name: "paper-new",
  spec: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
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

describe("useStartPaperTrading", () => {
  function renderStart() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(PAPER_QUERY_KEYS.sessions, [STOPPED_SESSION]);
    const { result } = renderHook(() => useStartPaperTrading(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("puts the new account at the top of the list straight away and then asks for the latest", async () => {
    stubBackend({ [PAPER_PATHS.start]: commandResponse(NEW_SESSION, 201) });
    const { queryClient, invalidate, result } = renderStart();

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual({ data: NEW_SESSION, meta: { dispatched: true } });
    expect(queryClient.getQueryData(PAPER_QUERY_KEYS.sessions)).toEqual([NEW_SESSION, STOPPED_SESSION]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: PAPER_QUERY_KEYS.sessions });
  });

  test.each([
    ["the settings break a rule", PAPER_VALIDATION_RESPONSE, "VALIDATION_ERROR", 422],
    ["one with the same name is running", ALREADY_RUNNING_RESPONSE, "PAPER_SESSION_ALREADY_RUNNING", 409],
    ["too many are running", TOO_MANY_SESSIONS_RESPONSE, "TOO_MANY_PAPER_SESSIONS", 429],
  ])(
    "keeps the list as it was and reports the backend error when %s",
    async (_label, response, code, status) => {
      stubBackend({ [PAPER_PATHS.start]: response });
      const { queryClient, invalidate, result } = renderStart();

      result.current.mutate(REQUEST);
      await waitFor(() => expect(result.current.isError).toBe(true));

      expect(result.current.error).toMatchObject({ code, status });
      expect(queryClient.getQueryData(PAPER_QUERY_KEYS.sessions)).toEqual([STOPPED_SESSION]);
      expect(invalidate).toHaveBeenCalledWith({ queryKey: PAPER_QUERY_KEYS.sessions });
    },
  );
});
