import { hasActiveTrainingJobs } from "@/hooks/useTraining";
import { formatCount } from "@/lib/format";
import type { ResourceView } from "@/lib/resourceView";
import type { StatusPresentation } from "@/lib/status";
import type { ApiError } from "@/services/apiError";
import {
  gateFailureDetailsSchema,
  TRAINING_TASKS,
  type GateCheck,
  type Model,
  type TrainingJob,
  type TrainingOptions,
  type TrainingTask,
} from "@/types/training";

type JobStatus = Pick<TrainingJob, "status">;

/** 模型在畫面上的名稱：名稱加上第幾版，例如 `setup-outcome-rf v1`。 */
export function describeModel(model: Pick<Model, "name" | "version">): string {
  return `${model.name} v${model.version}`;
}

/**
 * 這個工作在畫面上是否提供重新執行：所有還沒有成功的工作。
 * 失敗的會回到等待中重新訓練；等待中 / 執行中的後端只是重新派送，用在 worker 異常、工作卡住的時候。
 */
export function canRetryJob(job: JobStatus): boolean {
  return job.status !== "succeeded";
}

/** 重新執行按鈕上的文字：平常的，以及請求還在路上時的。 */
export interface RetryActionLabels {
  idle: string;
  busy: string;
}

/** 按鈕的名稱照後端實際會做的事：失敗的工作是重新執行，等待中 / 執行中的只是重新派送。 */
export function describeRetryAction(job: JobStatus): RetryActionLabels {
  return job.status === "failed"
    ? { idle: "重新執行", busy: "重新執行中…" }
    : { idle: "重新派送", busy: "重新派送中…" };
}

function countActiveJobs(jobs: readonly TrainingJob[]): number {
  return jobs.filter((job) => hasActiveTrainingJobs([job])).length;
}

/** 頁面標題下方的說明：載入中、取得失敗、有資料三種情況各有一句，數字由清單本身算出來。 */
export function describeTraining(view: ResourceView<readonly TrainingJob[]>): string {
  if (view.kind === "loading") {
    return "正在讀取訓練工作…";
  }
  if (view.kind === "error") {
    return "目前無法取得訓練工作。";
  }
  if (view.data.length === 0) {
    return "還沒有任何訓練工作。";
  }
  const activeCount = countActiveJobs(view.data);
  const progress = activeCount === 0 ? "" : `，其中 ${formatCount(activeCount)} 個進行中`;
  return `最近 ${formatCount(view.data.length)} 個訓練工作${progress}。`;
}

/**
 * 模型與基準比較的結論。只有後端判定「明確比基準好」（信賴區間整個大於 0）才說比基準好；
 * 區間包含 0 時直接說沒有比基準好，用琥珀色而不是綠色；整個區間小於 0 則是比基準差。
 */
export function describeBaselineVerdict(
  model: Pick<Model, "beats_baseline" | "headline">,
): StatusPresentation {
  if (model.beats_baseline) {
    return { label: "比基準好", tone: "positive" };
  }
  const improvement = model.headline?.improvement ?? null;
  if (improvement !== null && improvement.high < 0) {
    return { label: "比基準差", tone: "negative" };
  }
  return { label: "沒有比基準好", tone: "warning" };
}

/** 啟用門檻裡「測試集至少要幾筆」的代碼（`GET /training/options` 的 `gates`）。 */
const MIN_TEST_SAMPLES_GATE = "min_test_samples";

/** 測試集的樣本數是否少於啟用門檻。門檻還不知道（設定沒有回來）時不標示。 */
export function isTestSetSmall(samples: number, options: TrainingOptions | null): boolean {
  const minimum = options?.gates[MIN_TEST_SAMPLES_GATE];
  return minimum !== undefined && samples < minimum;
}

/** 一種模型目前使用中的是哪一個；沒有的時候是 null。 */
export interface ActiveModelSlot {
  task: TrainingTask;
  model: Model | null;
}

/** 每一種模型各自使用中的那一個（後端保證同一種最多一個）。 */
export function listActiveModels(activeModels: readonly Model[]): ActiveModelSlot[] {
  return TRAINING_TASKS.map((task) => ({
    task,
    model: activeModels.find((model) => model.task === task && model.is_active) ?? null,
  }));
}

/** 模型的設定裡記錄的校準方法；沒有記錄（或格式不對）時是 null。 */
export function readCalibrationMethod(spec: Readonly<Record<string, unknown>>): string | null {
  const method = spec.calibration;
  return typeof method === "string" ? method : null;
}

/**
 * 啟用被拒絕（409 MODEL_GATES_FAILED）時，後端在 `error.details.checks` 列出的每一項檢查。
 * 其他錯誤沒有這份清單，回傳空陣列。
 */
export function readGateChecks(error: ApiError): GateCheck[] {
  const parsed = gateFailureDetailsSchema.safeParse(error.details);
  return parsed.success ? parsed.data.checks : [];
}
