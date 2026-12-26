import { describe, expect, test } from "vitest";

import { ApiError } from "@/services/apiError";
import { BACKEND_UNREACHABLE } from "@/test/fixtures";
import {
  ACTIVE_MODEL,
  CLASSIFICATION_DETAIL,
  CLASSIFICATION_MODEL,
  FAILED_JOB,
  PENDING_JOB,
  REGRESSION_MODEL,
  RUNNING_JOB,
  SUCCEEDED_JOB,
  TRAINING_JOBS,
  TRAINING_OPTIONS,
} from "@/test/trainingFixtures";

import {
  canRetryJob,
  describeBaselineVerdict,
  describeModel,
  describeRetryAction,
  describeTraining,
  isTestSetSmall,
  listActiveModels,
  readCalibrationMethod,
  readGateChecks,
} from "./training";

describe("describeModel", () => {
  test("names a model by its name and version", () => {
    expect(describeModel(CLASSIFICATION_MODEL)).toBe("setup-outcome-rf v1");
  });
});

describe("canRetryJob", () => {
  test.each([PENDING_JOB, RUNNING_JOB, FAILED_JOB])("offers a retry for a $status job", (job) => {
    expect(canRetryJob(job)).toBe(true);
  });

  test("does not offer a retry once the model is registered", () => {
    expect(canRetryJob(SUCCEEDED_JOB)).toBe(false);
  });
});

describe("describeRetryAction", () => {
  test("calls it a rerun for a failed job", () => {
    expect(describeRetryAction(FAILED_JOB)).toEqual({ idle: "重新執行", busy: "重新執行中…" });
  });

  test("calls it a redispatch for a job that is still waiting or running", () => {
    expect(describeRetryAction(RUNNING_JOB)).toEqual({ idle: "重新派送", busy: "重新派送中…" });
  });
});

describe("describeTraining", () => {
  test("says the jobs are loading", () => {
    expect(describeTraining({ kind: "loading" })).toBe("正在讀取訓練工作…");
  });

  test("says the jobs could not be loaded", () => {
    const view = { kind: "error", error: BACKEND_UNREACHABLE, lastSuccessAt: null } as const;

    expect(describeTraining(view)).toBe("目前無法取得訓練工作。");
  });

  test("says there are none yet", () => {
    expect(describeTraining({ kind: "ready", data: [], refreshError: null })).toBe(
      "還沒有任何訓練工作。",
    );
  });

  test("counts the jobs in the list", () => {
    const view = { kind: "ready", data: TRAINING_JOBS, refreshError: null } as const;

    expect(describeTraining(view)).toBe("最近 2 個訓練工作。");
  });

  test("adds how many are still in progress", () => {
    const view = {
      kind: "ready",
      data: [PENDING_JOB, RUNNING_JOB, SUCCEEDED_JOB],
      refreshError: null,
    } as const;

    expect(describeTraining(view)).toBe("最近 3 個訓練工作，其中 2 個進行中。");
  });
});

describe("describeBaselineVerdict", () => {
  test("says so plainly when the model does not beat the baseline", () => {
    expect(describeBaselineVerdict(CLASSIFICATION_MODEL)).toEqual({
      label: "沒有比基準好",
      tone: "warning",
    });
  });

  test("says the model is worse when the whole interval is below zero", () => {
    const worse = {
      beats_baseline: false,
      headline: {
        ...REGRESSION_MODEL.headline!,
        improvement: { mean: -0.2, low: -0.3, high: -0.1 },
      },
    };

    expect(describeBaselineVerdict(worse)).toEqual({ label: "比基準差", tone: "negative" });
  });

  test("says the model is better only when the backend says so", () => {
    expect(describeBaselineVerdict(ACTIVE_MODEL)).toEqual({ label: "比基準好", tone: "positive" });
  });

  test("does not call a model without test numbers better", () => {
    expect(describeBaselineVerdict({ beats_baseline: false, headline: null })).toEqual({
      label: "沒有比基準好",
      tone: "warning",
    });
  });
});

describe("isTestSetSmall", () => {
  test("flags a test set below the activation threshold", () => {
    expect(isTestSetSmall(172, TRAINING_OPTIONS)).toBe(true);
  });

  test("does not flag a test set at or above the threshold", () => {
    expect(isTestSetSmall(200, TRAINING_OPTIONS)).toBe(false);
  });

  test("does not flag anything while the threshold is unknown", () => {
    expect(isTestSetSmall(172, null)).toBe(false);
    expect(isTestSetSmall(172, { ...TRAINING_OPTIONS, gates: {} })).toBe(false);
  });
});

describe("listActiveModels", () => {
  test("lists the model in use for each task, with nothing for tasks that have none", () => {
    expect(listActiveModels([ACTIVE_MODEL])).toEqual([
      { task: "classification", model: ACTIVE_MODEL },
      { task: "regression", model: null },
    ]);
  });
});

describe("readCalibrationMethod", () => {
  test("reads the calibration method from the stored spec", () => {
    expect(readCalibrationMethod(CLASSIFICATION_DETAIL.spec)).toBe("sigmoid");
  });

  test("is unknown when the spec does not say", () => {
    expect(readCalibrationMethod({})).toBeNull();
    expect(readCalibrationMethod({ calibration: 3 })).toBeNull();
  });
});

describe("readGateChecks", () => {
  test("reads every check from a refused activation", () => {
    const checks = [{ name: "test_samples", passed: false, detail: "測試集有 172 筆" }];
    const error = new ApiError({
      code: "MODEL_GATES_FAILED",
      message: "不能啟用",
      status: 409,
      details: { checks },
    });

    expect(readGateChecks(error)).toEqual(checks);
  });

  test("is empty when the error carries no checks", () => {
    const error = new ApiError({
      code: "MODEL_ALREADY_ACTIVE",
      message: "已經使用中",
      status: 409,
      details: null,
    });

    expect(readGateChecks(error)).toEqual([]);
    expect(readGateChecks(BACKEND_UNREACHABLE)).toEqual([]);
  });
});
