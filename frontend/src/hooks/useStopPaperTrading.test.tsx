// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  commandResponse,
  NOT_ACTIVE_RESPONSE,
  PAPER_PATHS,
  RUNNING_DETAIL,
  RUNNING_ID,
  RUNNING_SESSION,
  STOPPED_SESSION,
  STOPPING_SESSION,
} from "@/test/paperFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend } from "@/test/stubBackend";

import { PAPER_QUERY_KEYS } from "./usePaperTrading";
import { useStopPaperTrading } from "./useStopPaperTrading";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useStopPaperTrading", () => {
  function renderStop({ withDetail = true } = {}) {
    const { queryClient, wrapper } = createQueryTestContext();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    queryClient.setQueryData(PAPER_QUERY_KEYS.sessions, [RUNNING_SESSION, STOPPED_SESSION]);
    if (withDetail) {
      queryClient.setQueryData(PAPER_QUERY_KEYS.session(RUNNING_ID), RUNNING_DETAIL);
    }
    const { result } = renderHook(() => useStopPaperTrading(), { wrapper });

    return { queryClient, invalidate, result };
  }

  test("shows the account as stopping straight away, in the list and in its own content", async () => {
    stubBackend({ [PAPER_PATHS.stop]: commandResponse(STOPPING_SESSION, 202) });
    const { queryClient, invalidate, result } = renderStop();

    result.current.mutate(RUNNING_ID);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(PAPER_QUERY_KEYS.sessions)).toEqual([
      STOPPING_SESSION,
      STOPPED_SESSION,
    ]);
    expect(queryClient.getQueryData(PAPER_QUERY_KEYS.session(RUNNING_ID))).toEqual({
      ...RUNNING_DETAIL,
      ...STOPPING_SESSION,
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: PAPER_QUERY_KEYS.sessions });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: PAPER_QUERY_KEYS.session(RUNNING_ID) });
  });

  test("does not invent the account's content when it has not been read yet", async () => {
    stubBackend({ [PAPER_PATHS.stop]: commandResponse(STOPPING_SESSION, 202) });
    const { queryClient, result } = renderStop({ withDetail: false });

    result.current.mutate(RUNNING_ID);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(PAPER_QUERY_KEYS.session(RUNNING_ID))).toBeUndefined();
  });

  test("keeps everything as it was and asks for the real state when the backend refuses", async () => {
    stubBackend({ [PAPER_PATHS.stop]: NOT_ACTIVE_RESPONSE });
    const { queryClient, invalidate, result } = renderStop();

    result.current.mutate(RUNNING_ID);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({ code: "PAPER_SESSION_NOT_ACTIVE", status: 409 });
    expect(queryClient.getQueryData(PAPER_QUERY_KEYS.sessions)).toEqual([
      RUNNING_SESSION,
      STOPPED_SESSION,
    ]);
    expect(queryClient.getQueryData(PAPER_QUERY_KEYS.session(RUNNING_ID))).toEqual(RUNNING_DETAIL);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: PAPER_QUERY_KEYS.sessions });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: PAPER_QUERY_KEYS.session(RUNNING_ID) });
  });
});
