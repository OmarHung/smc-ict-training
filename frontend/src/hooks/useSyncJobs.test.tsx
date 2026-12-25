// @vitest-environment happy-dom
import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { FAILED_JOB, RUNNING_JOB, SUCCEEDED_JOB } from "@/test/marketFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import type { SyncJob } from "@/types/market";

import {
  MARKET_QUERY_KEYS,
  MARKET_REFRESH_INTERVAL_MS,
  MARKET_RETRY_INTERVAL_MS,
} from "./useMarketData";
import {
  COVERAGE_RECHECK_DELAY_MS,
  getSyncJobsRefetchInterval,
  hasActiveSyncJobs,
  SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS,
  useRefreshWhenSyncSettles,
} from "./useSyncJobs";

const PENDING_JOB: SyncJob = { ...RUNNING_JOB, id: "pending-job", status: "pending" };

describe("hasActiveSyncJobs", () => {
  test.each([
    ["a running job", [SUCCEEDED_JOB, RUNNING_JOB]],
    ["a pending job", [PENDING_JOB]],
  ])("is true when the list has %s", (_label, jobs) => {
    expect(hasActiveSyncJobs(jobs)).toBe(true);
  });

  test.each([
    ["every job has finished", [SUCCEEDED_JOB, FAILED_JOB]],
    ["the list is empty", []],
    ["the list has not loaded yet", undefined],
  ])("is false when %s", (_label, jobs) => {
    expect(hasActiveSyncJobs(jobs)).toBe(false);
  });
});

describe("getSyncJobsRefetchInterval", () => {
  test("polls every two seconds while a job is pending or running", () => {
    expect(getSyncJobsRefetchInterval([RUNNING_JOB], false)).toBe(
      SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS,
    );
    expect(SYNC_JOBS_ACTIVE_POLL_INTERVAL_MS).toBe(2_000);
  });

  test("goes back to once a minute when every job has finished", () => {
    expect(getSyncJobsRefetchInterval([SUCCEEDED_JOB, FAILED_JOB], false)).toBe(
      MARKET_REFRESH_INTERVAL_MS,
    );
  });

  test("does not poll quickly before the list has loaded", () => {
    expect(getSyncJobsRefetchInterval(undefined, false)).toBe(MARKET_REFRESH_INTERVAL_MS);
  });

  test("uses the retry interval after a failed request, even with jobs in progress", () => {
    expect(getSyncJobsRefetchInterval([RUNNING_JOB], true)).toBe(MARKET_RETRY_INTERVAL_MS);
  });
});

describe("useRefreshWhenSyncSettles", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  function renderSettleHook(isSyncActive: boolean) {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const hook = renderHook(({ isActive }) => useRefreshWhenSyncSettles(isActive), {
      initialProps: { isActive: isSyncActive },
      wrapper,
    });
    const invalidatedKeys = () => invalidate.mock.calls.map(([filters]) => filters?.queryKey);

    return { ...hook, invalidatedKeys };
  }

  test("refreshes what a sync writes once the last job finishes", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(true);

    rerender({ isActive: false });

    expect(invalidatedKeys()).toEqual([
      MARKET_QUERY_KEYS.coverage,
      MARKET_QUERY_KEYS.qualityReports,
      MARKET_QUERY_KEYS.symbols,
    ]);
  });

  test("asks for coverage again after the backend cache has expired", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(true);
    rerender({ isActive: false });
    const refreshedAtOnce = invalidatedKeys().length;

    vi.advanceTimersByTime(COVERAGE_RECHECK_DELAY_MS);

    expect(invalidatedKeys().slice(refreshedAtOnce)).toEqual([MARKET_QUERY_KEYS.coverage]);
    expect(COVERAGE_RECHECK_DELAY_MS).toBeGreaterThan(15_000);
  });

  test("does nothing while no sync has been running", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: false });
    vi.advanceTimersByTime(COVERAGE_RECHECK_DELAY_MS);

    expect(invalidatedKeys()).toEqual([]);
  });

  test("does not refresh when a sync starts", () => {
    const { rerender, invalidatedKeys } = renderSettleHook(false);

    rerender({ isActive: true });

    expect(invalidatedKeys()).toEqual([]);
  });

  test("drops the delayed refresh when the page is closed first", () => {
    const { rerender, unmount, invalidatedKeys } = renderSettleHook(true);
    rerender({ isActive: false });
    const refreshedAtOnce = invalidatedKeys().length;

    unmount();
    vi.advanceTimersByTime(COVERAGE_RECHECK_DELAY_MS);

    expect(invalidatedKeys()).toHaveLength(refreshedAtOnce);
  });
});
