// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  ANALYSIS_PATHS,
  ANALYSIS_RUNS,
  FAILED_RUN,
  PENDING_RUN,
  RUN_DETAIL,
  runDetailPath,
  RUNNING_RUN,
  SUCCEEDED_RUN,
} from "@/test/analysisFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { countRequests, stubBackend, successResponse } from "@/test/stubBackend";

import {
  ANALYSIS_QUERY_KEYS,
  ANALYSIS_REFRESH_INTERVAL_MS,
  ANALYSIS_RETRY_INTERVAL_MS,
  ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS,
  getAnalysisRunsRefetchInterval,
  hasActiveAnalysisRuns,
  useAnalysisRun,
  useAnalysisRuns,
  useRefreshWhenAnalysisSettles,
} from "./useAnalysisRuns";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("hasActiveAnalysisRuns", () => {
  test.each([
    ["a running run", [SUCCEEDED_RUN, RUNNING_RUN]],
    ["a pending run", [PENDING_RUN]],
  ])("is true when the list has %s", (_label, runs) => {
    expect(hasActiveAnalysisRuns(runs)).toBe(true);
  });

  test.each([
    ["every run has finished", [SUCCEEDED_RUN, FAILED_RUN]],
    ["the list is empty", []],
    ["the list has not loaded yet", undefined],
  ])("is false when %s", (_label, runs) => {
    expect(hasActiveAnalysisRuns(runs)).toBe(false);
  });
});

describe("getAnalysisRunsRefetchInterval", () => {
  test("polls every two seconds while a run is pending or running", () => {
    expect(getAnalysisRunsRefetchInterval([RUNNING_RUN], false)).toBe(
      ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS,
    );
    expect(ANALYSIS_RUNS_ACTIVE_POLL_INTERVAL_MS).toBe(2_000);
  });

  test("goes back to once a minute when every run has finished", () => {
    expect(getAnalysisRunsRefetchInterval([SUCCEEDED_RUN, FAILED_RUN], false)).toBe(
      ANALYSIS_REFRESH_INTERVAL_MS,
    );
  });

  test("does not poll quickly before the list has loaded", () => {
    expect(getAnalysisRunsRefetchInterval(undefined, false)).toBe(ANALYSIS_REFRESH_INTERVAL_MS);
  });

  test("uses the retry interval after a failed request, even with runs in progress", () => {
    expect(getAnalysisRunsRefetchInterval([RUNNING_RUN], true)).toBe(ANALYSIS_RETRY_INTERVAL_MS);
  });
});

describe("ANALYSIS_QUERY_KEYS", () => {
  test("keeps every snapshot and every overlay under a prefix that can be invalidated at once", () => {
    const snapshot = ANALYSIS_QUERY_KEYS.snapshot({ exchange: "okx", symbol: "BTC-USDT-SWAP" });

    expect(snapshot.slice(0, ANALYSIS_QUERY_KEYS.snapshots.length)).toEqual(
      ANALYSIS_QUERY_KEYS.snapshots,
    );
    expect(ANALYSIS_QUERY_KEYS.overlays).not.toEqual(ANALYSIS_QUERY_KEYS.snapshots);
  });
});

describe("useAnalysisRuns", () => {
  test("reads the list of runs from the backend", async () => {
    stubBackend({ [ANALYSIS_PATHS.runs]: successResponse(ANALYSIS_RUNS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useAnalysisRuns(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(ANALYSIS_RUNS));
  });
});

describe("useAnalysisRun", () => {
  test("reads the full record of one run, configuration included", async () => {
    stubBackend({ [runDetailPath(SUCCEEDED_RUN.id)]: successResponse(RUN_DETAIL) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useAnalysisRun(SUCCEEDED_RUN), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(RUN_DETAIL));
  });

  test("asks again once the list shows the run in a different status", async () => {
    const path = runDetailPath(RUNNING_RUN.id);
    const routes = { [path]: successResponse({ ...RUN_DETAIL, ...RUNNING_RUN }) };
    const fetchMock = stubBackend(routes);
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(({ run }) => useAnalysisRun(run), {
      initialProps: { run: RUNNING_RUN },
      wrapper,
    });
    await waitFor(() => expect(result.current.data?.status).toBe("running"));
    const finished = { ...RUNNING_RUN, status: "succeeded" as const };
    routes[path] = successResponse({ ...RUN_DETAIL, ...finished });

    rerender({ run: finished });

    await waitFor(() => expect(result.current.data?.status).toBe("succeeded"));
    expect(countRequests(fetchMock, path)).toBe(2);
  });
});

describe("useRefreshWhenAnalysisSettles", () => {
  function renderSettleHook(isAnalysisActive: boolean) {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const hook = renderHook(({ isActive }) => useRefreshWhenAnalysisSettles(isActive), {
      initialProps: { isActive: isAnalysisActive },
      wrapper,
    });
    const invalidatedKeys = () => invalidate.mock.calls.map(([filters]) => filters?.queryKey);

    return { ...hook, invalidatedKeys };
  }

  test("refreshes what reads the latest completed run once the last run finishes", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(true);

    rerender({ isActive: false });

    expect(invalidatedKeys()).toEqual([
      ANALYSIS_QUERY_KEYS.snapshots,
      ANALYSIS_QUERY_KEYS.overlays,
    ]);
  });

  test("does nothing while no run has been in progress", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: false });

    expect(invalidatedKeys()).toEqual([]);
  });

  test("does not refresh when a run starts", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: true });

    expect(invalidatedKeys()).toEqual([]);
  });
});
