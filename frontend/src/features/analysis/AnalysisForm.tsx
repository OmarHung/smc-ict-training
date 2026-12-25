"use client";

import { useId, useState, type FormEvent } from "react";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ChoiceField } from "@/components/ChoiceField";
import { DateTimeField } from "@/components/DateTimeField";
import { SubmitError } from "@/components/SubmitError";
import { SymbolField } from "@/components/SymbolField";
import { useRequestAnalysis } from "@/hooks/useRequestAnalysis";
import { toggleItem } from "@/lib/collections";
import { formatCount, shortRunId } from "@/lib/format";
import { hasErrors } from "@/lib/formInput";
import type { ResourceView } from "@/lib/resourceView";
import { ANALYSIS_RUN_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError } from "@/services/apiError";
import type { AnalysisRun } from "@/types/analysis";
import { TIMEFRAMES, type MarketSymbol } from "@/types/market";

import {
  buildAnalysisRequest,
  INITIAL_ANALYSIS_FORM_VALUES,
  validateAnalysisForm,
  type AnalysisFormErrors,
  type AnalysisFormValues,
} from "./analysisFormValues";

const NO_SYMBOLS: readonly MarketSymbol[] = [];

const TIMEFRAME_OPTIONS = TIMEFRAMES.map((value) => ({ value, label: value }));

const CONFIG_ROWS = 5;

type FieldGroupProps = {
  values: AnalysisFormValues;
  errors: AnalysisFormErrors;
  onChange: (patch: Partial<AnalysisFormValues>) => void;
};

/** 選填的時間範圍：留白表示不限制。 */
function RangeFields({ values, errors, onChange }: FieldGroupProps) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-3">
        <DateTimeField
          error={errors.start}
          label="開始時間 (UTC，選填)"
          onChange={(start) => onChange({ start })}
          value={values.start}
        />
        <DateTimeField
          error={errors.end}
          label="結束時間 (UTC，選填)"
          onChange={(end) => onChange({ end })}
          value={values.end}
        />
      </div>
      <p className="text-small text-muted">
        留白表示使用資料庫裡全部已收盤的 K 線；分析不會自動下載資料。
      </p>
    </div>
  );
}

/** 進階設定：JSON 物件的文字。參數名稱與範圍由後端檢查，這裡只確認它是合法的 JSON 物件。 */
function ConfigField({ values, errors, onChange }: FieldGroupProps) {
  const inputId = useId();
  const hintId = useId();
  const errorId = useId();
  const error = errors.config;

  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label className="text-small text-muted" htmlFor={inputId}>
        進階設定（JSON，選填）
      </label>
      <textarea
        aria-describedby={error === undefined ? hintId : `${hintId} ${errorId}`}
        aria-invalid={error !== undefined}
        className="figure w-full min-w-0 rounded-chip border border-control bg-ground px-3 py-2 text-ink aria-invalid:border-negative"
        id={inputId}
        onChange={(event) => onChange({ config: event.target.value })}
        rows={CONFIG_ROWS}
        spellCheck={false}
        value={values.config}
      />
      <p className="text-small text-muted" id={hintId}>
        只列出想改的參數，其餘使用預設值；格式是 JSON 物件，例如{" "}
        <span className="figure">{'{ "swing": { "external_left": 8 } }'}</span>。
      </p>
      {error !== undefined && (
        <span className="text-small break-words text-negative" id={errorId} role="alert">
          {error}
        </span>
      )}
    </div>
  );
}

/** 後端建立了哪些分析：每個時間框架一筆，附上狀態與編號，方便在分析紀錄裡找到它。 */
function CreatedRuns({ runs }: { runs: readonly AnalysisRun[] }) {
  return (
    <div className="flex flex-col gap-1" role="status">
      <p className="text-positive-ink">
        已建立 <span className="figure">{formatCount(runs.length)}</span>{" "}
        個分析，進度會顯示在分析紀錄：
      </p>
      <ul className="figure text-small text-secondary">
        {runs.map((run) => (
          <li key={run.id}>
            {`${run.symbol} ${run.timeframe} · ${ANALYSIS_RUN_STATUS_PRESENTATION[run.status].label} · ${shortRunId(run.id)}`}
          </li>
        ))}
      </ul>
    </div>
  );
}

type AnalysisFormProps = {
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  onRetrySymbols: () => void;
  className?: string;
};

/** 表單的狀態：欄位的值、欄位的錯誤，以及送出。 */
function useAnalysisForm(symbols: readonly MarketSymbol[]) {
  const [values, setValues] = useState<AnalysisFormValues>(INITIAL_ANALYSIS_FORM_VALUES);
  // 第一次按下送出之前不顯示欄位錯誤，之後隨著修改即時更新。
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);
  const mutation = useRequestAnalysis();

  const errors = hasTriedSubmit ? validateAnalysisForm(values, symbols) : {};
  const update = (patch: Partial<AnalysisFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setHasTriedSubmit(true);
    if (hasErrors(validateAnalysisForm(values, symbols))) {
      mutation.reset();
      return;
    }
    mutation.mutate(buildAnalysisRequest(values, symbols));
  };

  return { values, errors, mutation, update, handleSubmit };
}

/**
 * 建立分析的表單。送出後由後端在背景執行（每個時間框架一次分析）；
 * 成功時列出建立的分析，失敗時原樣顯示後端回報的錯誤。
 */
export function AnalysisForm({ symbolsView, onRetrySymbols, className }: AnalysisFormProps) {
  const symbols = symbolsView.kind === "ready" ? symbolsView.data : NO_SYMBOLS;
  const { values, errors, mutation, update, handleSubmit } = useAnalysisForm(symbols);

  return (
    <Card className={className} isBusy={mutation.isPending} title="建立分析 New Analysis">
      <form className="flex flex-col gap-5 px-card pb-card" noValidate onSubmit={handleSubmit}>
        <SymbolField
          error={errors.symbol}
          onRetry={onRetrySymbols}
          onToggle={(key) => update({ symbolKey: key })}
          selectedKeys={values.symbolKey === null ? [] : [values.symbolKey]}
          type="radio"
          view={symbolsView}
        />
        <ChoiceField
          error={errors.timeframes}
          hint="每個時間框架各建立一次分析。"
          legend="時間框架"
          name="analysis-timeframes"
          onChange={(timeframe) => update({ timeframes: toggleItem(values.timeframes, timeframe) })}
          options={TIMEFRAME_OPTIONS}
          selected={values.timeframes}
          type="checkbox"
        />
        <RangeFields errors={errors} onChange={update} values={values} />
        <ConfigField errors={errors} onChange={update} values={values} />
        <div>
          <Button disabled={mutation.isPending} type="submit">
            {mutation.isPending ? "送出中…" : "建立分析"}
          </Button>
        </div>
        {mutation.isError && (
          <SubmitError error={toApiError(mutation.error)} title="分析請求失敗" />
        )}
        {mutation.isSuccess && <CreatedRuns runs={mutation.data} />}
      </form>
    </Card>
  );
}
