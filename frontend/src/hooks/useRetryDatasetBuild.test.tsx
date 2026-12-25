// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ALREADY_BUILT_RESPONSE,
  BUILT_VERSION,
  datasetRetryPath,
  FAILED_VERSION,
  RETRIED_VERSION,
} from "@/test/datasetFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";

import { DATASET_QUERY_KEYS } from "./useDatasets";
import { useRetryDatasetBuild } from "./useRetryDatasetBuild";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRetryDatasetBuild", () => {
  function renderRetryBuild() {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(DATASET_QUERY_KEYS.versions, [BUILT_VERSION, FAILED_VERSION]);
    const { result } = renderHook(() => useRetryDatasetBuild(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the version as pending again straight away and then asks for the latest list", async () => {
    stubBackend({ [datasetRetryPath(FAILED_VERSION.id)]: successResponse(RETRIED_VERSION, 202) });
    const { queryClient, invalidate, result } = renderRetryBuild();

    result.current.mutate(FAILED_VERSION.id);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(DATASET_QUERY_KEYS.versions)).toEqual([
      BUILT_VERSION,
      RETRIED_VERSION,
    ]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: DATASET_QUERY_KEYS.versions });
  });

  test("keeps the list as it was and reports the backend error when the retry is refused", async () => {
    stubBackend({ [datasetRetryPath(BUILT_VERSION.id)]: ALREADY_BUILT_RESPONSE });
    const { queryClient, invalidate, result } = renderRetryBuild();

    result.current.mutate(BUILT_VERSION.id);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({
      code: "DATASET_ALREADY_BUILT",
      status: 409,
      message: "這個版本已經建好，不能重新執行",
    });
    expect(queryClient.getQueryData(DATASET_QUERY_KEYS.versions)).toEqual([
      BUILT_VERSION,
      FAILED_VERSION,
    ]);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: DATASET_QUERY_KEYS.versions });
  });
});
