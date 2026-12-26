import { afterEach, describe, expect, test, vi } from "vitest";

import { errorResponse } from "@/test/analysisFixtures";
import { metaResponse } from "@/test/datasetFixtures";
import { stubBackend, successResponse } from "@/test/stubBackend";
import {
  activatePath,
  ALREADY_SUCCEEDED_RESPONSE,
  ACTIVATED_DETAIL,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_METRICS,
  CLASSIFICATION_MODEL,
  CLASSIFICATION_MODEL_ID,
  deactivatePath,
  FAILED_JOB,
  GATES_FAILED_RESPONSE,
  jobRetryPath,
  metricsPath,
  modelPath,
  MODELS,
  modelsPath,
  PENDING_JOB,
  PREDICTIONS,
  PREDICTIONS_META,
  predictionsPath,
  REGRESSION_METRICS,
  REGRESSION_MODEL_ID,
  RETRIED_JOB,
  TRAINING_JOBS,
  TRAINING_OPTIONS,
  TRAINING_PATHS,
} from "@/test/trainingFixtures";
import type { TrainingJobRequest } from "@/types/training";

import {
  activateModel,
  buildModelsPath,
  buildPredictionsPath,
  deactivateModel,
  getModel,
  getModelMetrics,
  getModelPredictions,
  getModels,
  getTrainingJobs,
  getTrainingOptions,
  requestTraining,
  retryTraining,
} from "./trainingApi";

const REQUEST: TrainingJobRequest = {
  name: "expected-r-rf",
  dataset_version_id: PENDING_JOB.dataset.id,
  spec: { task: "regression", algorithm: "random_forest", use_sample_weight: true },
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("training options and jobs", () => {
  test("reads what can be chosen for a training job through the same-origin proxy", async () => {
    const fetchMock = stubBackend({ [TRAINING_PATHS.options]: successResponse(TRAINING_OPTIONS) });

    const options = await getTrainingOptions();

    expect(fetchMock.mock.calls[0][0]).toBe(TRAINING_PATHS.options);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("GET");
    expect(options).toEqual(TRAINING_OPTIONS);
  });

  test("reads the list of training jobs", async () => {
    stubBackend({ [TRAINING_PATHS.jobs]: successResponse(TRAINING_JOBS) });

    expect(await getTrainingJobs()).toEqual(TRAINING_JOBS);
  });

  test("rejects a job with a status the screen cannot present", async () => {
    stubBackend({
      [TRAINING_PATHS.jobs]: successResponse([{ ...FAILED_JOB, status: "cancelled" }]),
    });

    await expect(getTrainingJobs()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("posts a new training job and returns the job the backend created", async () => {
    const fetchMock = stubBackend({ [TRAINING_PATHS.jobs]: successResponse(PENDING_JOB, 202) });

    const job = await requestTraining(REQUEST);

    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe(TRAINING_PATHS.jobs);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(REQUEST);
    expect(job).toEqual(PENDING_JOB);
  });

  test("passes on the backend's refusal of a training request", async () => {
    stubBackend({
      [TRAINING_PATHS.jobs]: errorResponse(422, "ALGORITHM_UNAVAILABLE", "這個環境沒有安裝 xgboost"),
    });

    await expect(requestTraining(REQUEST)).rejects.toMatchObject({
      code: "ALGORITHM_UNAVAILABLE",
      status: 422,
      message: "這個環境沒有安裝 xgboost",
    });
  });

  test("asks the backend to run an unfinished job again", async () => {
    const path = jobRetryPath(FAILED_JOB.id);
    const fetchMock = stubBackend({ [path]: successResponse(RETRIED_JOB, 202) });

    const job = await retryTraining(FAILED_JOB.id);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(job).toEqual(RETRIED_JOB);
  });

  test("passes on the refusal to run a finished job again", async () => {
    stubBackend({ [jobRetryPath(FAILED_JOB.id)]: ALREADY_SUCCEEDED_RESPONSE });

    await expect(retryTraining(FAILED_JOB.id)).rejects.toMatchObject({
      code: "TRAINING_ALREADY_SUCCEEDED",
      status: 409,
    });
  });
});

describe("buildModelsPath", () => {
  test("asks for every model when no filter is set", () => {
    expect(buildModelsPath({})).toBe(TRAINING_PATHS.models);
  });

  test("puts only the filters that are set on the address", () => {
    expect(buildModelsPath({ task: "regression" })).toBe(modelsPath("task=regression"));
    expect(buildModelsPath({ isActive: true })).toBe(TRAINING_PATHS.activeModels);
    expect(buildModelsPath({ task: "classification", isActive: false })).toBe(
      modelsPath("task=classification&is_active=false"),
    );
  });
});

describe("models", () => {
  test("reads the models with the numbers they are compared by", async () => {
    stubBackend({ [TRAINING_PATHS.models]: successResponse(MODELS) });

    expect(await getModels({})).toEqual(MODELS);
  });

  test("keeps a model that has no test metrics to compare", async () => {
    stubBackend({
      [TRAINING_PATHS.models]: successResponse([{ ...CLASSIFICATION_MODEL, headline: null }]),
    });

    const [model] = await getModels({});

    expect(model.headline).toBeNull();
  });

  test("rejects a model of a kind the screen cannot present", async () => {
    stubBackend({
      [TRAINING_PATHS.models]: successResponse([{ ...CLASSIFICATION_MODEL, task: "ranking" }]),
    });

    await expect(getModels({})).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  test("reads one model with its report, explanation and activation checks", async () => {
    const path = modelPath(CLASSIFICATION_MODEL_ID);
    stubBackend({ [path]: successResponse(CLASSIFICATION_DETAIL) });

    expect(await getModel(CLASSIFICATION_MODEL_ID)).toEqual(CLASSIFICATION_DETAIL);
  });

  test("reads a model whose report and explanation are missing as having no data", async () => {
    const path = modelPath(CLASSIFICATION_MODEL_ID);
    stubBackend({
      [path]: successResponse({ ...CLASSIFICATION_DETAIL, report: {}, explanation: {} }),
    });

    const detail = await getModel(CLASSIFICATION_MODEL_ID);

    expect(detail.report).toEqual({ verdict: null, warnings: null, notes: null });
    expect(detail.explanation.features).toBeNull();
    expect(detail.explanation.notes).toBeNull();
    expect(detail.explanation.available).toBeNull();
  });

  test("rejects a report whose fields have the wrong type", async () => {
    const path = modelPath(CLASSIFICATION_MODEL_ID);
    stubBackend({
      [path]: successResponse({ ...CLASSIFICATION_DETAIL, report: { warnings: "太少" } }),
    });

    await expect(getModel(CLASSIFICATION_MODEL_ID)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });
});

describe("model metrics", () => {
  test("reads the per-split metrics of a classification model", async () => {
    stubBackend({ [metricsPath(CLASSIFICATION_MODEL_ID)]: successResponse(CLASSIFICATION_METRICS) });

    expect(await getModelMetrics(CLASSIFICATION_MODEL_ID)).toEqual(CLASSIFICATION_METRICS);
  });

  test("reads the per-target metrics of an expected R model", async () => {
    stubBackend({ [metricsPath(REGRESSION_MODEL_ID)]: successResponse(REGRESSION_METRICS) });

    expect(await getModelMetrics(REGRESSION_MODEL_ID)).toEqual(REGRESSION_METRICS);
  });

  test("reads metrics with missing sections as having no data instead of failing", async () => {
    stubBackend({
      [metricsPath(CLASSIFICATION_MODEL_ID)]: successResponse({
        model_id: CLASSIFICATION_MODEL_ID,
        task: "classification",
        splits: { test: {} },
      }),
    });

    const metrics = await getModelMetrics(CLASSIFICATION_MODEL_ID);

    expect(metrics.selection).toBeNull();
    expect(metrics.warnings).toBeNull();
    expect(metrics.splits).toEqual({
      test: { uncalibrated: null, calibrated: null, baseline: null, comparison: null },
    });
  });
});

describe("model predictions", () => {
  test("puts the page and the split on the address", () => {
    expect(buildPredictionsPath(CLASSIFICATION_MODEL_ID, { limit: 25, offset: 50 })).toBe(
      predictionsPath(CLASSIFICATION_MODEL_ID, "limit=25&offset=50"),
    );
    expect(
      buildPredictionsPath(CLASSIFICATION_MODEL_ID, { limit: 25, offset: 0, split: "test" }),
    ).toBe(predictionsPath(CLASSIFICATION_MODEL_ID));
  });

  test("reads one page of predictions with the total", async () => {
    stubBackend({
      [predictionsPath(CLASSIFICATION_MODEL_ID)]: metaResponse(PREDICTIONS, PREDICTIONS_META),
    });

    const page = await getModelPredictions(CLASSIFICATION_MODEL_ID, {
      limit: 25,
      offset: 0,
      split: "test",
    });

    expect(page).toEqual({ data: PREDICTIONS, meta: PREDICTIONS_META });
  });

  test("rejects a page without the paging information", async () => {
    stubBackend({ [predictionsPath(CLASSIFICATION_MODEL_ID)]: successResponse(PREDICTIONS) });

    await expect(
      getModelPredictions(CLASSIFICATION_MODEL_ID, { limit: 25, offset: 0, split: "test" }),
    ).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
});

describe("activation", () => {
  test("asks the backend to activate a model and returns the model it reports", async () => {
    const path = activatePath(CLASSIFICATION_MODEL_ID);
    const fetchMock = stubBackend({ [path]: successResponse(ACTIVATED_DETAIL) });

    const model = await activateModel(CLASSIFICATION_MODEL_ID);

    expect(fetchMock.mock.calls[0][0]).toBe(path);
    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(model.is_active).toBe(true);
  });

  test("passes on every check when the backend refuses to activate a model", async () => {
    stubBackend({ [activatePath(CLASSIFICATION_MODEL_ID)]: GATES_FAILED_RESPONSE });

    await expect(activateModel(CLASSIFICATION_MODEL_ID)).rejects.toMatchObject({
      code: "MODEL_GATES_FAILED",
      status: 409,
      details: { checks: expect.arrayContaining([expect.objectContaining({ name: "test_samples" })]) },
    });
  });

  test("asks the backend to deactivate a model", async () => {
    const path = deactivatePath(CLASSIFICATION_MODEL_ID);
    const fetchMock = stubBackend({ [path]: successResponse(CLASSIFICATION_DETAIL) });

    const model = await deactivateModel(CLASSIFICATION_MODEL_ID);

    expect(fetchMock.mock.calls[0][1]?.method).toBe("POST");
    expect(model.is_active).toBe(false);
  });
});
