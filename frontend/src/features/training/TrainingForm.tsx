"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ChoiceField } from "@/components/ChoiceField";
import { ErrorState } from "@/components/ErrorState";
import { SelectField } from "@/components/SelectField";
import { SubmitError } from "@/components/SubmitError";
import { TextField } from "@/components/TextField";
import { useRequestTraining } from "@/hooks/useRequestTraining";
import { formatCount, shortRunId } from "@/lib/format";
import { hasErrors } from "@/lib/formInput";
import type { ResourceView } from "@/lib/resourceView";
import { TRAINING_JOB_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError } from "@/services/apiError";
import type { DatasetVersion } from "@/types/dataset";
import {
  TRAINING_TASKS,
  type TrainingJob,
  type TrainingOptions,
  type TrainingTask,
} from "@/types/training";

import { AlgorithmField } from "./AlgorithmField";
import { DatasetVersionField } from "./DatasetVersionField";
import { HyperparameterFields } from "./HyperparameterFields";
import {
  buildTrainingRequest,
  findAlgorithm,
  INITIAL_TRAINING_FORM_VALUES,
  listAlgorithms,
  MAX_SEED,
  selectAlgorithm,
  selectTask,
  validateTrainingForm,
  type TrainingFormErrors,
  type TrainingFormValues,
} from "./trainingFormValues";
import {
  describeCalibration,
  describeClassWeight,
  describeTask,
  describeTaskPurpose,
} from "./trainingLabels";

const TITLE = "建立訓練工作 New Training";
const SAMPLE_WEIGHT_OPTION = "on";
const BACKEND_DEFAULT = "使用後端的預設值";

/** 後端提供、而且前端認得的模型種類。 */
function listTasks(options: TrainingOptions): TrainingTask[] {
  return TRAINING_TASKS.filter((task) => options.tasks.includes(task));
}

type TaskFieldProps = {
  options: TrainingOptions;
  value: TrainingTask | "";
  error?: string;
  onChange: (task: TrainingTask) => void;
};

/** 模型的種類：分類模型輸出停利 / 停損 / 逾時的機率，迴歸模型輸出 Expected R。 */
function TaskField({ options, value, error, onChange }: TaskFieldProps) {
  const tasks = listTasks(options);
  const purposes = tasks.map((task) => `${describeTask(task)}：${describeTaskPurpose(task)}`);

  return (
    <ChoiceField
      error={error}
      hint={`${purposes.join("；")}。`}
      legend="模型的種類 task"
      name="training-task"
      onChange={onChange}
      options={tasks.map((task) => ({ value: task, label: describeTask(task) }))}
      selected={value === "" ? [] : [value]}
      type="radio"
    />
  );
}

type SettingsProps = {
  options: TrainingOptions;
  values: TrainingFormValues;
  onChange: (patch: Partial<TrainingFormValues>) => void;
};

/** 只有分類模型才有的設定：機率校準與類別權重。迴歸模型沒有這兩項。 */
function ClassificationSettings({ options, values, onChange }: SettingsProps) {
  const defaultCalibration = options.default_calibration[values.task];
  const calibrationDefault =
    defaultCalibration === undefined
      ? BACKEND_DEFAULT
      : `${BACKEND_DEFAULT}（${describeCalibration(defaultCalibration)}）`;

  return (
    <>
      <SelectField
        emptyLabel={calibrationDefault}
        hint="校準器用驗證集配適，把模型輸出的分數調整成機率；不校準的模型不能啟用。"
        label="校準方法 calibration"
        onChange={(calibration) => onChange({ calibration })}
        options={options.calibration_methods.map((method) => ({
          value: method,
          label: describeCalibration(method),
        }))}
        value={values.calibration}
      />
      <SelectField
        emptyLabel={BACKEND_DEFAULT}
        hint="平衡 Balanced 會把樣本較少的類別調得比較重要。"
        label="類別權重 class_weight"
        onChange={(classWeight) => onChange({ classWeight })}
        options={options.class_weights.map((weight) => ({
          value: weight,
          label: describeClassWeight(weight),
        }))}
        value={values.classWeight}
      />
    </>
  );
}

/** 兩種模型都有的設定：樣本權重與亂數種子。 */
function CommonSettings({
  options,
  values,
  errors,
  onChange,
}: SettingsProps & { errors: TrainingFormErrors }) {
  return (
    <>
      <ChoiceField
        hint="勾選時使用資料集為每筆樣本算好的權重 sample_weight；取消時每筆樣本一樣重要。"
        legend="樣本權重 use_sample_weight"
        name="training-sample-weight"
        onChange={() => onChange({ useSampleWeight: !values.useSampleWeight })}
        options={[{ value: SAMPLE_WEIGHT_OPTION, label: "使用樣本權重" }]}
        selected={values.useSampleWeight ? [SAMPLE_WEIGHT_OPTION] : []}
        type="checkbox"
      />
      <TextField
        error={errors.seed}
        hint={`留白使用後端的預設值 ${formatCount(options.default_seed)}（可填 0 到 ${formatCount(MAX_SEED)} 的整數）。`}
        inputMode="numeric"
        label="亂數種子 seed"
        onChange={(seed) => onChange({ seed })}
        value={values.seed}
      />
    </>
  );
}

/** 後端建立了哪一個訓練工作：名稱、狀態與編號，方便在清單裡找到它。 */
function CreatedJob({ job }: { job: TrainingJob }) {
  const status = TRAINING_JOB_STATUS_PRESENTATION[job.status].label;

  return (
    <p className="text-positive-ink" role="status">
      已建立訓練工作 <span className="figure">{job.name}</span>（{status} ·{" "}
      <span className="figure">{shortRunId(job.id)}</span>），進度會顯示在訓練工作清單。
    </p>
  );
}

/** 表單的狀態：欄位的值、欄位的錯誤，以及送出。 */
function useTrainingForm(options: TrainingOptions) {
  const [values, setValues] = useState<TrainingFormValues>(INITIAL_TRAINING_FORM_VALUES);
  // 第一次按下送出之前不顯示欄位錯誤，之後隨著修改即時更新。
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);
  const mutation = useRequestTraining();

  const errors = hasTriedSubmit ? validateTrainingForm(values, options) : {};
  const update = (patch: Partial<TrainingFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const updateParam = (name: string, value: string) =>
    setValues((current) => ({ ...current, params: { ...current.params, [name]: value } }));
  const chooseTask = (task: TrainingTask) => setValues((current) => selectTask(current, task));
  const chooseAlgorithm = (algorithm: string) =>
    setValues((current) => selectAlgorithm(current, algorithm));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setHasTriedSubmit(true);
    if (hasErrors(validateTrainingForm(values, options))) {
      mutation.reset();
      return;
    }
    mutation.mutate(buildTrainingRequest(values, options));
  };

  return { values, errors, mutation, update, updateParam, chooseTask, chooseAlgorithm, handleSubmit };
}

type DatasetsProps = {
  datasetsView: ResourceView<readonly DatasetVersion[]>;
  onRetryDatasets: () => void;
};

type FormBodyProps = DatasetsProps & {
  options: TrainingOptions;
  className?: string;
};

type TrainingFormState = ReturnType<typeof useTrainingForm>;

type FormSectionProps = {
  form: TrainingFormState;
  options: TrainingOptions;
};

/** 模型的種類、演算法，以及選了演算法之後它的超參數。 */
function AlgorithmFields({ form, options }: FormSectionProps) {
  const { values, errors } = form;
  const algorithm = findAlgorithm(options, values);

  return (
    <>
      <TaskField error={errors.task} onChange={form.chooseTask} options={options} value={values.task} />
      <AlgorithmField
        algorithms={listAlgorithms(options, values.task)}
        error={errors.algorithm}
        hasTask={values.task !== ""}
        onChange={form.chooseAlgorithm}
        value={values.algorithm}
      />
      {algorithm !== null && (
        <HyperparameterFields
          algorithm={algorithm}
          errors={errors}
          onChange={form.updateParam}
          values={values}
        />
      )}
    </>
  );
}

/** 送出按鈕，以及後端的回應：失敗時原樣顯示錯誤，成功時說明建立了哪一個工作。 */
function SubmitArea({ mutation }: Pick<TrainingFormState, "mutation">) {
  return (
    <>
      <div>
        <Button disabled={mutation.isPending} type="submit">
          {mutation.isPending ? "送出中…" : "開始訓練"}
        </Button>
      </div>
      {mutation.isError && (
        <SubmitError error={toApiError(mutation.error)} title="建立訓練工作的請求失敗" />
      )}
      {mutation.isSuccess && <CreatedJob job={mutation.data} />}
    </>
  );
}

function TrainingFormBody({ options, datasetsView, onRetryDatasets, className }: FormBodyProps) {
  const form = useTrainingForm(options);
  const { values, errors, mutation, update } = form;

  return (
    <Card className={className} isBusy={mutation.isPending} title={TITLE}>
      <form className="flex flex-col gap-5 px-card pb-card" noValidate onSubmit={form.handleSubmit}>
        <TextField
          error={errors.name}
          hint="同名的模型已經存在時，訓練出來的是它的下一個版本。"
          label="模型名稱"
          onChange={(name) => update({ name })}
          value={values.name}
        />
        <DatasetVersionField
          error={errors.dataset}
          onChange={(datasetVersionId) => update({ datasetVersionId })}
          onRetry={onRetryDatasets}
          value={values.datasetVersionId}
          view={datasetsView}
        />
        <AlgorithmFields form={form} options={options} />
        {values.task === "classification" && (
          <ClassificationSettings onChange={update} options={options} values={values} />
        )}
        <CommonSettings errors={errors} onChange={update} options={options} values={values} />
        <SubmitArea mutation={mutation} />
      </form>
    </Card>
  );
}

type TrainingFormProps = DatasetsProps & {
  optionsView: ResourceView<TrainingOptions>;
  onRetryOptions: () => void;
  className?: string;
};

/**
 * 建立訓練工作的表單。可以選的演算法、超參數的範圍與預設值都來自 `/api/v1/training/options`：
 * 還沒有取得時不顯示表單，取不到就說取不到，不提供寫死的選項。
 * 送出後由後端在背景訓練；成功時說明建立了哪一個工作，失敗時原樣顯示後端回報的錯誤。
 */
export function TrainingForm({
  optionsView,
  datasetsView,
  onRetryOptions,
  onRetryDatasets,
  className,
}: TrainingFormProps) {
  if (optionsView.kind === "ready") {
    return (
      <TrainingFormBody
        className={className}
        datasetsView={datasetsView}
        onRetryDatasets={onRetryDatasets}
        options={optionsView.data}
      />
    );
  }

  return (
    <Card className={className} isBusy={optionsView.kind === "loading"} title={TITLE}>
      {optionsView.kind === "loading" ? (
        <p className="px-card pb-card text-muted" role="status">
          正在讀取可以選的演算法與超參數…
        </p>
      ) : (
        <ErrorState
          error={optionsView.error}
          lastSuccessAt={optionsView.lastSuccessAt}
          onRetry={onRetryOptions}
          title="無法取得訓練的選項"
        />
      )}
    </Card>
  );
}
