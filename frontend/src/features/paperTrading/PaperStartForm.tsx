"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ErrorState } from "@/components/ErrorState";
import { SubmitError } from "@/components/SubmitError";
import { SymbolField } from "@/components/SymbolField";
import { TextField } from "@/components/TextField";
import { AiFilterFields } from "@/features/backtesting/AiFilterFields";
import {
  addAiFilter,
  removeAiFilter,
  updateAiFilter,
  type AiFilterValues,
} from "@/features/backtesting/aiFilterValues";
import { DefinitionsField } from "@/features/backtesting/BacktestForm";
import { ACCOUNT_FIELDS, type NumberField } from "@/features/backtesting/backtestFormFields";
import { CostFields } from "@/features/backtesting/CostFields";
import { ExecutionFields } from "@/features/backtesting/ExecutionFields";
import { NumberFields } from "@/features/backtesting/NumberFields";
import { RiskSettings } from "@/features/backtesting/RiskSettings";
import { useStartPaperTrading } from "@/hooks/useStartPaperTrading";
import { toggleItem } from "@/lib/collections";
import { formatCount, shortRunId } from "@/lib/format";
import { hasErrors } from "@/lib/formInput";
import type { ResourceView } from "@/lib/resourceView";
import { PAPER_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError } from "@/services/apiError";
import type { PaperCommandResult } from "@/services/paperTradingApi";
import type { MarketSymbol } from "@/types/market";
import type { PaperOptions } from "@/types/paperTrading";
import type { Model } from "@/types/training";

import {
  buildPaperStartRequest,
  initialPaperFormValues,
  toStrategyOptions,
  validatePaperForm,
  type PaperFormValues,
} from "./paperFormValues";
import { toPaperWording } from "./paperWording";

const TITLE = "開始模擬交易 Start Paper Trading";
const NO_SYMBOLS: readonly MarketSymbol[] = [];
const NO_MODELS: readonly Model[] = [];

function describeModelFilter(maxFilters: number): string {
  return (
    `模擬交易一次最多使用 ${formatCount(maxFilters)} 個模型。` +
    "模型的分數只是多一道門檻：分數低於門檻、或算不出分數的 Setup 不交易。" +
    "模型只能用在它訓練時的那一種輸入上，不符合時後端會拒絕；沒有通過啟用門檻的模型只能當作研究。"
  );
}

/** 表單的狀態：欄位的值、欄位的錯誤，以及送出。 */
function usePaperForm(
  options: PaperOptions,
  symbols: readonly MarketSymbol[],
  models: readonly Model[],
  onStarted: (sessionId: string) => void,
) {
  // 預設值只在表單第一次出現時從後端的設定帶入，之後不會蓋掉使用者已經改過的內容。
  const [values, setValues] = useState<PaperFormValues>(() => initialPaperFormValues(options));
  // 第一次按下送出之前不顯示欄位錯誤，之後隨著修改即時更新。
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);
  const mutation = useStartPaperTrading();

  const errors = hasTriedSubmit ? validatePaperForm(values, options, symbols, models) : {};
  const update = (patch: Partial<PaperFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const updateNumber = (field: NumberField, value: string) =>
    setValues((current) => ({ ...current, [field]: value }));
  const updateFilters = (change: (filters: readonly AiFilterValues[]) => AiFilterValues[]) =>
    setValues((current) => ({ ...current, aiFilters: change(current.aiFilters) }));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setHasTriedSubmit(true);
    if (hasErrors(validatePaperForm(values, options, symbols, models))) {
      mutation.reset();
      return;
    }
    mutation.mutate(buildPaperStartRequest(values, options, symbols), {
      onSuccess: (result) => onStarted(result.data.id),
    });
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

type PaperFormState = ReturnType<typeof usePaperForm>;

/** 後端建立了哪一個帳戶，以及有沒有成功通知背景工作。 */
function StartedSession({ result }: { result: PaperCommandResult }) {
  const { data: session, meta } = result;
  const status = PAPER_STATUS_PRESENTATION[session.status].label;

  return (
    <p className="text-secondary" role="status">
      已開始模擬交易 <span className="figure text-ink">{session.name}</span>（{status} ·{" "}
      <span className="figure">{shortRunId(session.id)}</span>
      ），下方已經切換到這個帳戶。第一根撮合 K 線收盤之後才會有帳戶的內容。
      {!meta.dispatched && "沒有成功通知背景工作立刻處理，排程下一次執行時才會開始。"}
    </p>
  );
}

type SubmitAreaProps = Pick<PaperFormState, "mutation"> & {
  options: PaperOptions;
};

/** 送出按鈕，以及後端的回應：失敗時原樣顯示錯誤（422 / 409 / 429…），成功時說明建立了哪一個帳戶。 */
function SubmitArea({ mutation, options }: SubmitAreaProps) {
  return (
    <>
      <p className="text-small text-muted">
        送出之後由排程在背景處理；成交全部是模擬的，不會送出任何真實的委託。同時進行的模擬交易最多{" "}
        {formatCount(options.limits.max_running_sessions)} 個。
      </p>
      <div>
        <Button disabled={mutation.isPending} type="submit">
          {mutation.isPending ? "送出中…" : "開始模擬交易"}
        </Button>
      </div>
      {mutation.isError && (
        <SubmitError error={toApiError(mutation.error)} title="開始模擬交易的請求失敗" />
      )}
      {mutation.isSuccess && <StartedSession result={mutation.data} />}
    </>
  );
}

type SourcesProps = {
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  /** 可以選的模型（`GET /api/v1/models`）。 */
  modelsView: ResourceView<readonly Model[]>;
  onRetrySymbols: () => void;
  onRetryModels: () => void;
  /** 後端建立帳戶之後呼叫，頁面切換到那個帳戶。 */
  onStarted: (sessionId: string) => void;
  className?: string;
};

type FormSectionProps = {
  form: PaperFormState;
  options: PaperOptions;
};

/** 帳戶的範圍：名稱、最多幾天、Setup 定義與標的。沒有時間範圍：開始時間由後端在啟動當下決定。 */
function ScopeFields({
  form,
  options,
  symbolsView,
  onRetrySymbols,
}: FormSectionProps & Pick<SourcesProps, "symbolsView" | "onRetrySymbols">) {
  const { values, errors, update } = form;
  const { default_session_days: defaultDays, max_session_days: maxDays } = options.limits;

  return (
    <>
      <TextField
        error={errors.name}
        hint="也是策略的名稱：同名、設定相同的沿用同一個策略版本，設定不同就是新的版本。"
        label="模擬交易名稱"
        onChange={(name) => update({ name })}
        value={values.name}
      />
      <TextField
        error={errors.maxDays}
        hint={`到期自動停止。留白使用預設值（${formatCount(defaultDays)} 天），最多 ${formatCount(maxDays)} 天。`}
        inputMode="numeric"
        label="最多進行幾天 max_days"
        onChange={(maxDaysText) => update({ maxDays: maxDaysText })}
        value={values.maxDays}
      />
      <DefinitionsField
        errors={errors}
        onChange={update}
        options={toStrategyOptions(options)}
        values={values}
      />
      <SymbolField
        error={errors.symbols}
        onRetry={onRetrySymbols}
        onToggle={(key) => update({ symbolKeys: toggleItem(values.symbolKeys, key) })}
        selectedKeys={values.symbolKeys}
        view={symbolsView}
      />
    </>
  );
}

/** 撮合、交易成本、帳戶與風險限制：一開始都是後端的預設值，規則與回測相同。 */
function SettingsFields({ form, options }: FormSectionProps) {
  const { values, errors, update, updateNumber } = form;

  return (
    <>
      <ExecutionFields
        errors={errors}
        onChange={update}
        options={toStrategyOptions(options)}
        values={values}
      />
      <CostFields errors={errors} onChange={updateNumber} reword={toPaperWording} values={values} />
      <NumberFields
        errors={errors}
        onChange={updateNumber}
        reword={toPaperWording}
        specs={ACCOUNT_FIELDS}
        values={values}
      />
      <RiskSettings errors={errors} onChange={updateNumber} values={values} />
    </>
  );
}

type FormBodyProps = SourcesProps & {
  options: PaperOptions;
};

function PaperStartFormBody({
  options,
  symbolsView,
  modelsView,
  onRetrySymbols,
  onRetryModels,
  onStarted,
  className,
}: FormBodyProps) {
  const symbols = symbolsView.kind === "ready" ? symbolsView.data : NO_SYMBOLS;
  const models = modelsView.kind === "ready" ? modelsView.data : NO_MODELS;
  const form = usePaperForm(options, symbols, models, onStarted);
  const maxFilters = options.limits.max_ai_filters;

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
          hint={describeModelFilter(maxFilters)}
          maxFilters={maxFilters}
          modelsView={modelsView}
          onAdd={form.addFilter}
          onChange={form.changeFilter}
          onRemove={form.removeFilter}
          onRetryModels={onRetryModels}
        />
        <SubmitArea mutation={form.mutation} options={options} />
      </form>
    </Card>
  );
}

type PaperStartFormProps = SourcesProps & {
  optionsView: ResourceView<PaperOptions>;
  onRetryOptions: () => void;
};

/**
 * 開始模擬交易的表單，沿用回測表單的欄位（Setup 定義、標的、撮合與成本、帳戶、風險、模型門檻），
 * 沒有時間範圍，多一個「最多幾天」。可以選的內容與每一個預設值都來自
 * `/api/v1/paper-trading/options`：還沒有取得時不顯示表單，取不到就說取不到，不提供寫死的選項或預設值。
 * 送出前先檢查與後端相同的規則；後端拒絕時（422 / 409 / 429…）原樣顯示它回報的錯誤。
 */
export function PaperStartForm({
  optionsView,
  symbolsView,
  modelsView,
  onRetryOptions,
  onRetrySymbols,
  onRetryModels,
  onStarted,
  className,
}: PaperStartFormProps) {
  if (optionsView.kind === "ready") {
    return (
      <PaperStartFormBody
        className={className}
        modelsView={modelsView}
        onRetryModels={onRetryModels}
        onRetrySymbols={onRetrySymbols}
        onStarted={onStarted}
        options={optionsView.data}
        symbolsView={symbolsView}
      />
    );
  }

  return (
    <Card className={className} isBusy={optionsView.kind === "loading"} title={TITLE}>
      {optionsView.kind === "loading" ? (
        <p className="px-card pb-card text-muted" role="status">
          正在讀取模擬交易的選項與預設值…
        </p>
      ) : (
        <ErrorState
          error={optionsView.error}
          lastSuccessAt={optionsView.lastSuccessAt}
          onRetry={onRetryOptions}
          title="無法取得模擬交易的選項"
        />
      )}
    </Card>
  );
}
