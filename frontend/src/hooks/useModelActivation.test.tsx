// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { createQueryTestContext } from "@/test/renderWithProviders";
import { stubBackend, successResponse } from "@/test/stubBackend";
import {
  ACTIVATED_DETAIL,
  activatePath,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_MODEL_ID,
  deactivatePath,
  GATES_FAILED_RESPONSE,
  NOT_ACTIVE_RESPONSE,
} from "@/test/trainingFixtures";

import { useActivateModel, useDeactivateModel } from "./useModelActivation";
import { TRAINING_QUERY_KEYS } from "./useTraining";

const MODEL_KEY = TRAINING_QUERY_KEYS.model(CLASSIFICATION_MODEL_ID);

afterEach(() => {
  vi.unstubAllGlobals();
});

function createContext(cached = CLASSIFICATION_DETAIL) {
  const { queryClient, wrapper } = createQueryTestContext();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  queryClient.setQueryData(MODEL_KEY, cached);

  return { queryClient, invalidate, wrapper };
}

function expectListsAndDetailsRefreshed(invalidate: ReturnType<typeof createContext>["invalidate"]) {
  expect(invalidate).toHaveBeenCalledWith({ queryKey: TRAINING_QUERY_KEYS.modelLists });
  expect(invalidate).toHaveBeenCalledWith({ queryKey: TRAINING_QUERY_KEYS.modelDetails });
}

describe("useActivateModel", () => {
  test("shows the model as in use straight away and refreshes every list and detail", async () => {
    stubBackend({ [activatePath(CLASSIFICATION_MODEL_ID)]: successResponse(ACTIVATED_DETAIL) });
    const { queryClient, invalidate, wrapper } = createContext();
    const { result } = renderHook(() => useActivateModel(), { wrapper });

    result.current.mutate(CLASSIFICATION_MODEL_ID);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(MODEL_KEY)).toEqual(ACTIVATED_DETAIL);
    expectListsAndDetailsRefreshed(invalidate);
  });

  test("keeps the model as it was and reports every check when activation is refused", async () => {
    stubBackend({ [activatePath(CLASSIFICATION_MODEL_ID)]: GATES_FAILED_RESPONSE });
    const { queryClient, invalidate, wrapper } = createContext();
    const { result } = renderHook(() => useActivateModel(), { wrapper });

    result.current.mutate(CLASSIFICATION_MODEL_ID);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({ code: "MODEL_GATES_FAILED", status: 409 });
    expect(queryClient.getQueryData(MODEL_KEY)).toEqual(CLASSIFICATION_DETAIL);
    expectListsAndDetailsRefreshed(invalidate);
  });
});

describe("useDeactivateModel", () => {
  test("shows the model as no longer in use and refreshes every list and detail", async () => {
    stubBackend({
      [deactivatePath(CLASSIFICATION_MODEL_ID)]: successResponse(CLASSIFICATION_DETAIL),
    });
    const { queryClient, invalidate, wrapper } = createContext(ACTIVATED_DETAIL);
    const { result } = renderHook(() => useDeactivateModel(), { wrapper });

    result.current.mutate(CLASSIFICATION_MODEL_ID);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(queryClient.getQueryData(MODEL_KEY)).toEqual(CLASSIFICATION_DETAIL);
    expectListsAndDetailsRefreshed(invalidate);
  });

  test("reports the backend error when the model is not in use", async () => {
    stubBackend({ [deactivatePath(CLASSIFICATION_MODEL_ID)]: NOT_ACTIVE_RESPONSE });
    const { invalidate, wrapper } = createContext();
    const { result } = renderHook(() => useDeactivateModel(), { wrapper });

    result.current.mutate(CLASSIFICATION_MODEL_ID);
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toMatchObject({ code: "MODEL_NOT_ACTIVE", status: 409 });
    expectListsAndDetailsRefreshed(invalidate);
  });
});
