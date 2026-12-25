// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import {
  BUILT_DETAIL,
  BUILT_VERSION,
  DATASET_PATHS,
  DATASET_STATISTICS,
  DATASET_VERSIONS,
  datasetPath,
  FAILED_VERSION,
  metaResponse,
  PENDING_VERSION,
  RUNNING_VERSION,
  SAMPLES,
  SAMPLES_META,
  samplesPath,
  SETUP_DEFINITIONS,
  statisticsPath,
} from "@/test/datasetFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { countRequests, stubBackend, successResponse } from "@/test/stubBackend";
import type { SampleQuery } from "@/types/dataset";

import { ANALYSIS_QUERY_KEYS } from "./useAnalysisRuns";
import {
  DATASET_QUERY_KEYS,
  DATASETS_ACTIVE_POLL_INTERVAL_MS,
  DATASETS_REFRESH_INTERVAL_MS,
  DATASETS_RETRY_INTERVAL_MS,
  getDatasetsRefetchInterval,
  hasActiveDatasetBuilds,
  useDatasetSamples,
  useDatasetStatistics,
  useDatasetVersion,
  useDatasetVersions,
  useRefreshWhenDatasetBuildSettles,
  useSetupDefinitions,
} from "./useDatasets";

const FIRST_PAGE: SampleQuery = { limit: 25, offset: 0 };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("hasActiveDatasetBuilds", () => {
  test.each([
    ["a running build", [BUILT_VERSION, RUNNING_VERSION]],
    ["a pending build", [PENDING_VERSION]],
  ])("is true when the list has %s", (_label, versions) => {
    expect(hasActiveDatasetBuilds(versions)).toBe(true);
  });

  test.each([
    ["every build has finished", [BUILT_VERSION, FAILED_VERSION]],
    ["the list is empty", []],
    ["the list has not loaded yet", undefined],
  ])("is false when %s", (_label, versions) => {
    expect(hasActiveDatasetBuilds(versions)).toBe(false);
  });
});

describe("getDatasetsRefetchInterval", () => {
  test("polls every two seconds while a build is pending or running", () => {
    expect(getDatasetsRefetchInterval([RUNNING_VERSION], false)).toBe(
      DATASETS_ACTIVE_POLL_INTERVAL_MS,
    );
    expect(DATASETS_ACTIVE_POLL_INTERVAL_MS).toBe(2_000);
  });

  test("goes back to once a minute when every build has finished", () => {
    expect(getDatasetsRefetchInterval([BUILT_VERSION, FAILED_VERSION], false)).toBe(
      DATASETS_REFRESH_INTERVAL_MS,
    );
  });

  test("uses the retry interval after a failed request, even with builds in progress", () => {
    expect(getDatasetsRefetchInterval([RUNNING_VERSION], true)).toBe(DATASETS_RETRY_INTERVAL_MS);
  });
});

describe("DATASET_QUERY_KEYS", () => {
  test("keeps the setups drawn on the chart under the overlay prefix the chart refreshes", () => {
    const { setupOverlays } = DATASET_QUERY_KEYS;

    expect(setupOverlays.slice(0, ANALYSIS_QUERY_KEYS.overlays.length)).toEqual(
      ANALYSIS_QUERY_KEYS.overlays,
    );
    expect(setupOverlays.length).toBeGreaterThan(ANALYSIS_QUERY_KEYS.overlays.length);
  });

  test("gives every page and every filter of the samples its own entry", () => {
    const first = DATASET_QUERY_KEYS.samples(BUILT_VERSION.id, FIRST_PAGE);
    const second = DATASET_QUERY_KEYS.samples(BUILT_VERSION.id, { ...FIRST_PAGE, offset: 25 });

    expect(first).not.toEqual(second);
  });
});

describe("useDatasetVersions", () => {
  test("reads the list of versions from the backend", async () => {
    stubBackend({ [DATASET_PATHS.list]: successResponse(DATASET_VERSIONS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useDatasetVersions(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(DATASET_VERSIONS));
  });
});

describe("useDatasetVersion", () => {
  test("reads the full record of one version", async () => {
    stubBackend({ [datasetPath(BUILT_VERSION.id)]: successResponse(BUILT_DETAIL) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useDatasetVersion(BUILT_VERSION), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(BUILT_DETAIL));
  });

  test("asks again once the list shows the version in a different status", async () => {
    const path = datasetPath(RUNNING_VERSION.id);
    const running = { ...BUILT_DETAIL, ...RUNNING_VERSION, source_data: null, quality: null };
    const routes = { [path]: successResponse(running) };
    const fetchMock = stubBackend(routes);
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(({ version }) => useDatasetVersion(version), {
      initialProps: { version: RUNNING_VERSION },
      wrapper,
    });
    await waitFor(() => expect(result.current.data?.status).toBe("running"));
    const finished = { ...RUNNING_VERSION, status: "succeeded" as const };
    routes[path] = successResponse({ ...BUILT_DETAIL, ...finished });

    rerender({ version: finished });

    await waitFor(() => expect(result.current.data?.status).toBe("succeeded"));
    expect(countRequests(fetchMock, path)).toBe(2);
  });
});

describe("useDatasetStatistics", () => {
  test("reads the statistics of a built version", async () => {
    stubBackend({ [statisticsPath(BUILT_VERSION.id)]: successResponse(DATASET_STATISTICS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useDatasetStatistics(BUILT_VERSION.id), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(DATASET_STATISTICS));
  });

  test("reports the backend answer once, without retrying", async () => {
    const path = statisticsPath(BUILT_VERSION.id);
    const fetchMock = stubBackend({
      [path]: errorResponse(409, "DATASET_NOT_READY", "這個版本還沒建好"),
    });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useDatasetStatistics(BUILT_VERSION.id), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "DATASET_NOT_READY", status: 409 });
    expect(countRequests(fetchMock, path)).toBe(1);
  });
});

describe("useDatasetSamples", () => {
  test("reads one page of samples with the total", async () => {
    stubBackend({ [samplesPath(BUILT_VERSION.id)]: metaResponse(SAMPLES, SAMPLES_META) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useDatasetSamples(BUILT_VERSION.id, FIRST_PAGE), {
      wrapper,
    });

    await waitFor(() => expect(result.current.data).toEqual({ data: SAMPLES, meta: SAMPLES_META }));
  });

  test("keeps showing the previous page until the next one arrives", async () => {
    const nextPath = samplesPath(BUILT_VERSION.id, "limit=25&offset=25");
    const nextMeta = { ...SAMPLES_META, offset: 25 };
    stubBackend({
      [samplesPath(BUILT_VERSION.id)]: metaResponse(SAMPLES, SAMPLES_META),
      [nextPath]: metaResponse([SAMPLES[1]], nextMeta),
    });
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(
      ({ query }) => useDatasetSamples(BUILT_VERSION.id, query),
      { initialProps: { query: FIRST_PAGE }, wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ query: { ...FIRST_PAGE, offset: 25 } });

    expect(result.current.data?.meta).toEqual(SAMPLES_META);
    expect(result.current.isPlaceholderData).toBe(true);
    await waitFor(() => expect(result.current.data?.meta).toEqual(nextMeta));
    expect(result.current.isPlaceholderData).toBe(false);
  });
});

describe("useSetupDefinitions", () => {
  test("reads the built-in setup definitions", async () => {
    stubBackend({ [DATASET_PATHS.definitions]: successResponse(SETUP_DEFINITIONS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useSetupDefinitions(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(SETUP_DEFINITIONS));
  });
});

describe("useRefreshWhenDatasetBuildSettles", () => {
  function renderSettleHook(isBuildActive: boolean) {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const hook = renderHook(({ isActive }) => useRefreshWhenDatasetBuildSettles(isActive), {
      initialProps: { isActive: isBuildActive },
      wrapper,
    });
    const invalidatedKeys = () => invalidate.mock.calls.map(([filters]) => filters?.queryKey);

    return { ...hook, invalidatedKeys };
  }

  test("refreshes the setups drawn on the chart once the last build finishes", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(true);

    rerender({ isActive: false });

    expect(invalidatedKeys()).toEqual([DATASET_QUERY_KEYS.setupOverlays]);
  });

  test("does nothing while no build has been in progress", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: false });

    expect(invalidatedKeys()).toEqual([]);
  });

  test("does not refresh when a build starts", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: true });

    expect(invalidatedKeys()).toEqual([]);
  });
});
