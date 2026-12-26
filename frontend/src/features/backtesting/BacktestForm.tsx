"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ChoiceField } from "@/components/ChoiceField";
import { DateTimeField } from "@/components/DateTimeField";
import { ErrorState } from "@/components/ErrorState";
import { SubmitError } from "@/components/SubmitError";
import { SymbolField } from "@/components/SymbolField";
import { TextField } from "@/components/TextField";
import { useRequestBacktest } from "@/hooks/useRequestBacktest";
import { toggleItem } from "@/lib/collections";
import { shortRunId } from "@/lib/format";
import { hasErrors } from "@/lib/formInput";
import type { ResourceView } from "@/lib/resourceView";
import { BACKTEST_JOB_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError } from "@/services/apiError";
import type { BacktestJob, BacktestOptions } from "@/types/backtest";
import type { MarketSymbol } from "@/types/market";
import type { Model } from "@/types/training";

import { AiFilterFields } from "./AiFilterFields";
import {
  addAiFilter,
  removeAiFilter,
  updateAiFilter,
  type AiFilterValues,
} from "./aiFilterValues";
import { ACCOUNT_FIELDS, type NumberField } from "./backtestFormFields";
import {
  buildBacktestRequest,
  initialBacktestFormValues,
  validateBacktestForm,
  type BacktestFormErrors,
  type BacktestFormValues,
  type StrategyFormErrors,
  type StrategyFormValues,
} from "./backtestFormValues";
import { backtestHref } from "./backtests";
import { CostFields } from "./CostFields";
import { ExecutionFields } from "./ExecutionFields";
import { NumberFields } from "./NumberFields";
import { RiskSettings } from "./RiskSettings";

const TITLE = "建立回測 New Backtest";
const NO_SYMBOLS: readonly MarketSymbol[] = [];
const NO_MODELS: readonly Model[] = [];

type FieldGroupProps = {
  values: BacktestFormValues;
  errors: BacktestFormErrors;
  onChange: (patch: Partial<BacktestFormValues>) => void;
};

type DefinitionsFieldProps = {
  options: BacktestOptions;
  values: StrategyFormValues;
  errors: StrategyFormErrors;
  onChange: (patch: Partial<StrategyFormValues>) => void;
};

/** Setup 定義：選項來自後端，名稱後面是 Setup 所在的時間框架。回測與模擬交易的表單共用。 */
export function DefinitionsField({ options, values, errors, onChange }: DefinitionsFieldProps) {
  return (
    <ChoiceField
      error={errors.definitions}
      hint={`最多 ${options.limits.max_definitions} 份；括號裡是 Setup 所在的時間框架。`}
      legend="Setup 定義"
      name="backtest-definitions"
      onChange={(name) => onChange({ definitions: toggleItem(values.definitions, name) })}
      options={options.definitions.map((definition) => ({
        value: definition.name,
        label: `${definition.name}（${definition.timeframe}）`,
      }))}
      selected={values.definitions}
      type="checkbox"
    />
  );
}

/** 回測的起訖時間。 */
function RangeFields({ values, errors, onChange }: FieldGroupProps) {
  return (
    <div className="flex flex-wrap gap-3">
      <DateTimeField
        error={errors.start}
        label="開始時間 (UTC)"
        onChange={(start) => onChange({ start })}
        value={values.start}
      />
      <DateTimeField
        error={errors.end}
        label="結束時間 (UTC)"
        onChange={(end) => onChange({ end })}
        value={values.end}
      />
    </div>
  );
}

/** 後端建立了哪一個回測：名稱、狀態與編號，並連到它的明細。 */
function CreatedJob({ job }: { job: BacktestJob }) {
  const status = BACKTEST_JOB_STATUS_PRESENTATION[job.status].label;

  return (
    <p className="text-positive-ink" role="status">
      已建立回測 <span className="figure">{job.name}</span>（{status} ·{" "}
      <span className="figure">{shortRunId(job.id)}</span>），進度會顯示在回測清單。
      <Link
        className="ml-1 text-ink underline decoration-control underline-offset-4 hover:decoration-ink"
        href={backtestHref(job.id)}
      >
        檢視這個回測
      </Link>
    </p>
  );
}

/** 表單的狀態：欄位的值、欄位的錯誤，以及送出。 */
function useBacktestForm(
  options: BacktestOptions,
  symbols: readonly MarketSymbol[],
  models: readonly Model[],
) {
  // 預設值只在表單第一次出現時從後端的設定帶入，之後不會蓋掉使用者已經改過的內容。
  const [values, setValues] = useState<BacktestFormValues>(() =>
    initialBacktestFormValues(options),
  );
  // 第一次按下送出之前不顯示欄位錯誤，之後隨著修改即時更新。
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);
  const mutation = useRequestBacktest();

  const errors = hasTriedSubmit ? validateBacktestForm(values, options, symbols, models) : {};
  const update = (patch: Partial<BacktestFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const updateNumber = (field: NumberField, value: string) =>
    setValues((current) => ({ ...current, [field]: value }));
  const updateFilters = (change: (filters: readonly AiFilterValues[]) => AiFilterValues[]) =>
    setValues((current) => ({ ...current, aiFilters: change(current.aiFilters) }));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setHasTriedSubmit(true);
    if (hasErrors(validateBacktestForm(values, options, symbols, models))) {
      mutation.reset();
      return;
    }
    mutation.mutate(buildBacktestRequest(values, options, symbols));
  };

  return {
    values,
    errors,
    mutation,
    update,
    updateNumber,
    addFilter: () => updateFilters(addAiFilter),
    removeFilter: (key: string) => updateFilters((filters) => removeAiFilter(filters, key)),
    changeFilter: (key: string, patch: Partial<Pick<AiFilterValues, "modelId" | "threshold">>) =>
      updateFilters((filters) => updateAiFilter(filters, key, patch)),
    handleSubmit,
  };
}

type BacktestFormState = ReturnType<typeof useBacktestForm>;

/** 送出按鈕，以及後端的回應：失敗時原樣顯示錯誤，成功時說明建立了哪一個回測。 */
function SubmitArea({ mutation }: Pick<BacktestFormState, "mutation">) {
  return (
    <>
      <div>
        <Button disabled={mutation.isPending} type="submit">
          {mutation.isPending ? "送出中…" : "開始回測"}
        </Button>
      </div>
      {mutation.isError && (
        <SubmitError error={toApiError(mutation.error)} title="建立回測的請求失敗" />
      )}
      {mutation.isSuccess && <CreatedJob job={mutation.data} />}
    </>
  );
}

type SourcesProps = {
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  /** AI 過濾可以選的模型（`GET /api/v1/models`）。 */
  modelsView: ResourceView<readonly Model[]>;
  onRetrySymbols: () => void;
  onRetryModels: () => void;
  className?: string;
};

type FormSectionProps = {
  form: BacktestFormState;
  options: BacktestOptions;
};

/** 回測的範圍：名稱、Setup 定義、標的與起訖時間。 */
function ScopeFields({
  form,
  options,
  symbolsView,
  onRetrySymbols,
}: FormSectionProps & Pick<SourcesProps, "symbolsView" | "onRetrySymbols">) {
  const { values, errors, update } = form;

  return (
    <>
      <TextField
        error={errors.name}
        hint="用來在回測清單裡分辨這一次回測。"
        label="回測名稱"
        onChange={(name) => update({ name })}
        value={values.name}
      />
      <DefinitionsField errors={errors} onChange={update} options={options} values={values} />
      <SymbolField
        error={errors.symbols}
        onRetry={onRetrySymbols}
        onToggle={(key) => update({ symbolKeys: toggleItem(values.symbolKeys, key) })}
        selectedKeys={values.symbolKeys}
        view={symbolsView}
      />
      <RangeFields errors={errors} onChange={update} values={values} />
    </>
  );
}

/** 撮合、交易成本、帳戶與風險限制：一開始都是後端的預設值。 */
function SettingsFields({ form, options }: FormSectionProps) {
  const { values, errors, update, updateNumber } = form;

  return (
    <>
      <ExecutionFields errors={errors} onChange={update} options={options} values={values} />
      <CostFields errors={errors} onChange={updateNumber} values={values} />
      <NumberFields
        errors={errors}
        onChange={updateNumber}
        specs={ACCOUNT_FIELDS}
        values={values}
      />
      <RiskSettings errors={errors} onChange={updateNumber} values={values} />
    </>
  );
}

type FormBodyProps = SourcesProps & {
  options: BacktestOptions;
};

function BacktestFormBody({
  options,
  symbolsView,
  modelsView,
  onRetrySymbols,
  onRetryModels,
  className,
}: FormBodyProps) {
  const symbols = symbolsView.kind === "ready" ? symbolsView.data : NO_SYMBOLS;
  const models = modelsView.kind === "ready" ? modelsView.data : NO_MODELS;
  const form = useBacktestForm(options, symbols, models);

  return (
    <Card className={className} isBusy={form.mutation.isPending} title={TITLE}>
      <form className="flex flex-col gap-5 px-card pb-card" noValidate onSubmit={form.handleSubmit}>
        <ScopeFields
          form={form}
          onRetrySymbols={onRetrySymbols}
          options={options}
          symbolsView={symbolsView}
        />
        <SettingsFields form={form} options={options} />
        <AiFilterFields
          errors={form.errors}
          filters={form.values.aiFilters}
          maxFilters={options.limits.max_ai_filters}
          modelsView={modelsView}
          onAdd={form.addFilter}
          onChange={form.changeFilter}
          onRemove={form.removeFilter}
          onRetryModels={onRetryModels}
        />
        <SubmitArea mutation={form.mutation} />
      </form>
    </Card>
  );
}

type BacktestFormProps = SourcesProps & {
  optionsView: ResourceView<BacktestOptions>;
  onRetryOptions: () => void;
};

/**
 * 建立回測的表單。可以選的 Setup 定義、撮合時間框架、進場方式，以及每一個預設值都來自
 * `/api/v1/backtests/options`：還沒有取得時不顯示表單，取不到就說取不到，不提供寫死的選項或預設值。
 * 送出前先檢查與後端相同的規則（回測一定包含手續費與滑價）；送出後由後端在背景執行，
 * 成功時說明建立了哪一個回測，失敗時原樣顯示後端回報的錯誤。
 */
export function BacktestForm({
  optionsView,
  symbolsView,
  modelsView,
  onRetryOptions,
  onRetrySymbols,
  onRetryModels,
  className,
}: BacktestFormProps) {
  if (optionsView.kind === "ready") {
    return (
      <BacktestFormBody
        className={className}
        modelsView={modelsView}
        onRetryModels={onRetryModels}
        onRetrySymbols={onRetrySymbols}
        options={optionsView.data}
        symbolsView={symbolsView}
      />
    );
  }

  return (
    <Card className={className} isBusy={optionsView.kind === "loading"} title={TITLE}>
      {optionsView.kind === "loading" ? (
        <p className="px-card pb-card text-muted" role="status">
          正在讀取回測的選項與預設值…
        </p>
      ) : (
        <ErrorState
          error={optionsView.error}
          lastSuccessAt={optionsView.lastSuccessAt}
          onRetry={onRetryOptions}
          title="無法取得回測的選項"
        />
      )}
    </Card>
  );
}
