// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { BUILT_VERSION, DATASET_PATHS, PENDING_VERSION } from "@/test/datasetFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import type { DatasetBuildRequest } from "@/types/dataset";

import { DATASET_QUERY_KEYS } from "./useDatasets";
import { useRequestDatasetBuild } from "./useRequestDatasetBuild";

const REQUEST: DatasetBuildRequest = {
  name: "btc-eth-2026",
  recipe: {
    exchange: "okx",
    symbols: ["BTC-USDT-SWAP"],
    start: "2026-06-01T00:00:00Z",
    end: "2026-12-01T00:00:00Z",
    definitions: ["order_block_retest_1h"],
  },
};

const NO_CANDLES_RESPONSE = errorResponse(
  422,
  "NO_CANDLES",
  "BTC-USDT-SWAP 1H 在指定範圍內沒有已收盤的 K 線",
);

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRequestDatasetBuild", () => {
  function renderRequestBuild() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(DATASET_QUERY_KEYS.versions, [BUILT_VERSION]);
    const { result } = renderHook(() => useRequestDatasetBuild(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the created version in the list straight away and then asks for the latest", async () => {
    stubBackend({ [DATASET_PATHS.build]: successResponse(PENDING_VERSION, 202) });
    const { queryClient, invalidate, result } = renderRequestBuild();

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual(PENDING_VERSION);
    expect(queryClient.getQueryData(DATASET_QUERY_KEYS.versions)).toEqual([
      PENDING_VERSION,
      BUILT_VERSION,
    ]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: DATASET_QUERY_KEYS.versions });
  });

  test("keeps the list as it was and reports the backend error when the request is refused", async () => {
    stubBackend({ [DATASET_PATHS.build]: NO_CANDLES_RESPONSE });
    const { queryClient, invalidate, result } = renderRequestBuild();

    result.current.mutate(REQUEST);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({
      code: "NO_CANDLES",
      status: 422,
      message: "BTC-USDT-SWAP 1H 在指定範圍內沒有已收盤的 K 線",
    });
    expect(queryClient.getQueryData(DATASET_QUERY_KEYS.versions)).toEqual([BUILT_VERSION]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: DATASET_QUERY_KEYS.versions });
  });
});
