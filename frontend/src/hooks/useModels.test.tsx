// @vitest-environment happy-dom
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { metaResponse } from "@/test/datasetFixtures";
import { createQueryTestContext } from "@/test/renderWithProviders";
import { countRequests, stubBackend, successResponse } from "@/test/stubBackend";
import {
  ACTIVE_MODEL,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_METRICS,
  CLASSIFICATION_MODEL_ID,
  metricsPath,
  modelPath,
  MODELS,
  modelsPath,
  PREDICTIONS,
  PREDICTIONS_META,
  predictionsPath,
  REGRESSION_MODEL,
  TRAIN_PREDICTION,
  TRAINING_PATHS,
} from "@/test/trainingFixtures";
import type { PredictionQuery } from "@/types/training";

import { useModel, useModelMetrics, useModelPredictions, useModels } from "./useModels";

const TEST_PAGE: PredictionQuery = { split: "test", limit: 25, offset: 0 };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useModels", () => {
  test("reads every model when there is no filter", async () => {
    stubBackend({ [TRAINING_PATHS.models]: successResponse(MODELS) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModels({}), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(MODELS));
  });

  test("asks the backend for one task when the list is filtered", async () => {
    stubBackend({ [modelsPath("task=regression")]: successResponse([REGRESSION_MODEL]) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModels({ task: "regression" }), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual([REGRESSION_MODEL]));
  });

  test("asks the backend for the models in use", async () => {
    stubBackend({ [TRAINING_PATHS.activeModels]: successResponse([ACTIVE_MODEL]) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModels({ isActive: true }), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual([ACTIVE_MODEL]));
  });
});

describe("useModel", () => {
  test("reads the full record of one model", async () => {
    stubBackend({ [modelPath(CLASSIFICATION_MODEL_ID)]: successResponse(CLASSIFICATION_DETAIL) });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModel(CLASSIFICATION_MODEL_ID), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(CLASSIFICATION_DETAIL));
  });

  test("reports the backend answer once, without retrying", async () => {
    const path = modelPath(CLASSIFICATION_MODEL_ID);
    const fetchMock = stubBackend({ [path]: errorResponse(404, "NOT_FOUND", "找不到這個模型") });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModel(CLASSIFICATION_MODEL_ID), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "NOT_FOUND", status: 404 });
    expect(countRequests(fetchMock, path)).toBe(1);
  });
});

describe("useModelMetrics", () => {
  test("reads the evaluation report of one model", async () => {
    stubBackend({
      [metricsPath(CLASSIFICATION_MODEL_ID)]: successResponse(CLASSIFICATION_METRICS),
    });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModelMetrics(CLASSIFICATION_MODEL_ID), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual(CLASSIFICATION_METRICS));
  });
});

describe("useModelPredictions", () => {
  test("reads one page of predictions with the total", async () => {
    stubBackend({
      [predictionsPath(CLASSIFICATION_MODEL_ID)]: metaResponse(PREDICTIONS, PREDICTIONS_META),
    });
    const { wrapper } = createQueryTestContext();

    const { result } = renderHook(() => useModelPredictions(CLASSIFICATION_MODEL_ID, TEST_PAGE), {
      wrapper,
    });

    await waitFor(() =>
      expect(result.current.data).toEqual({ data: PREDICTIONS, meta: PREDICTIONS_META }),
    );
  });

  test("keeps showing the previous page until the other split arrives", async () => {
    const trainMeta = { total: 1, limit: 25, offset: 0 };
    stubBackend({
      [predictionsPath(CLASSIFICATION_MODEL_ID)]: metaResponse(PREDICTIONS, PREDICTIONS_META),
      [predictionsPath(CLASSIFICATION_MODEL_ID, "limit=25&offset=0&split=train")]: metaResponse(
        [TRAIN_PREDICTION],
        trainMeta,
      ),
    });
    const { wrapper } = createQueryTestContext();
    const { result, rerender } = renderHook(
      ({ query }) => useModelPredictions(CLASSIFICATION_MODEL_ID, query),
      { initialProps: { query: TEST_PAGE }, wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    rerender({ query: { ...TEST_PAGE, split: "train" } });

    expect(result.current.data?.meta).toEqual(PREDICTIONS_META);
    expect(result.current.isPlaceholderData).toBe(true);
    await waitFor(() => expect(result.current.data?.meta).toEqual(trainMeta));
    expect(result.current.isPlaceholderData).toBe(false);
  });
});
