// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ANALYSIS_PATHS, errorResponse, SNAPSHOT } from "@/test/analysisFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { useAnalysisSnapshot } from "./useAnalysisSnapshot";

const BTC = { exchange: "okx", symbol: "BTC-USDT-SWAP" };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useAnalysisSnapshot", () => {
  test("reads the snapshot of the chosen symbol", async () => {
    stubBackend({ [ANALYSIS_PATHS.snapshot]: successResponse(SNAPSHOT) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useAnalysisSnapshot(BTC), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(SNAPSHOT));
  });

  test("asks for nothing until a symbol is chosen", () => {
    const fetchMock = stubBackend({});
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useAnalysisSnapshot(null), { wrapper });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.fetchStatus).toBe("idle");
  });

  test("reports the backend answer when no analysis has completed, without retrying", async () => {
    const fetchMock = stubBackend({
      [ANALYSIS_PATHS.snapshot]: errorResponse(404, "NOT_FOUND", "BTC-USDT-SWAP 尚未有完成的分析"),
    });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useAnalysisSnapshot(BTC), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "NOT_FOUND", status: 404 });
    expect(fetchMock).toHaveBeenCalledOnce();
  });
});
