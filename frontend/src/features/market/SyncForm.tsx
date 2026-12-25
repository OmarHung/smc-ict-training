"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ChoiceField } from "@/components/ChoiceField";
import { DateTimeField } from "@/components/DateTimeField";
import { SubmitError } from "@/components/SubmitError";
import { SymbolField } from "@/components/SymbolField";
import { useRequestSync } from "@/hooks/useRequestSync";
import { toggleItem } from "@/lib/collections";
import { formatCount } from "@/lib/format";
import { hasErrors } from "@/lib/formInput";
import type { ResourceView } from "@/lib/resourceView";
import { toApiError } from "@/services/apiError";
import {
  REQUESTABLE_SYNC_MODES,
  SYNC_DATA_TYPES,
  TIMEFRAMES,
  type MarketSymbol,
  type RequestableSyncMode,
} from "@/types/market";

import { labelFor, SYNC_DATA_TYPE_LABELS, SYNC_MODE_LABELS } from "./labels";
import {
  buildSyncRequest,
  INITIAL_SYNC_FORM_VALUES,
  needsTimeframes,
  validateSyncForm,
  type SyncFormErrors,
  type SyncFormValues,
} from "./syncFormValues";

const NO_SYMBOLS: readonly MarketSymbol[] = [];

const DATA_TYPE_OPTIONS = SYNC_DATA_TYPES.map((value) => ({
  value,
  label: labelFor(SYNC_DATA_TYPE_LABELS, value),
}));

const TIMEFRAME_OPTIONS = TIMEFRAMES.map((value) => ({ value, label: value }));

const MODE_OPTIONS = REQUESTABLE_SYNC_MODES.map((value) => ({
  value,
  label: `${labelFor(SYNC_MODE_LABELS, value)} ${value}`,
}));

const MODE_HINTS: Record<RequestableSyncMode, string> = {
  incremental: "從已有資料的結尾同步到現在，不需要指定時間。",
  backfill: "下載指定區間的歷史資料，需要起訖時間。",
};

type SyncOptionFieldsProps = {
  values: SyncFormValues;
  errors: SyncFormErrors;
  onChange: (patch: Partial<SyncFormValues>) => void;
};

/** 回補的起訖時間。 */
function BackfillRangeFields({ values, errors, onChange }: SyncOptionFieldsProps) {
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

/** 標的以外的選項：資料類型、時間框架、模式，以及回補的起訖時間。 */
function SyncOptionFields({ values, errors, onChange }: SyncOptionFieldsProps) {
  const usesTimeframes = needsTimeframes(values);

  return (
    <>
      <ChoiceField
        error={errors.dataTypes}
        legend="資料類型"
        name="data_types"
        onChange={(dataType) => onChange({ dataTypes: toggleItem(values.dataTypes, dataType) })}
        options={DATA_TYPE_OPTIONS}
        selected={values.dataTypes}
        type="checkbox"
      />
      <ChoiceField
        disabled={!usesTimeframes}
        error={errors.timeframes}
        hint={usesTimeframes ? undefined : "只有 K 線需要時間框架。"}
        legend="時間框架"
        name="timeframes"
        onChange={(timeframe) => onChange({ timeframes: toggleItem(values.timeframes, timeframe) })}
        options={TIMEFRAME_OPTIONS}
        selected={values.timeframes}
        type="checkbox"
      />
      <ChoiceField
        hint={MODE_HINTS[values.mode]}
        legend="模式"
        name="mode"
        onChange={(mode) => onChange({ mode })}
        options={MODE_OPTIONS}
        selected={[values.mode]}
        type="radio"
      />
      {/* 增量模式的起點由後端決定：起訖時間的欄位不顯示，也不會送出。 */}
      {values.mode === "backfill" && (
        <BackfillRangeFields errors={errors} onChange={onChange} values={values} />
      )}
    </>
  );
}

type SyncFormProps = {
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  onRetrySymbols: () => void;
  className?: string;
};

/**
 * 建立同步工作的表單。送出後由後端在背景執行；
 * 成功時顯示建立了幾個工作，失敗時顯示後端回報的錯誤。
 */
export function SyncForm({ symbolsView, onRetrySymbols, className }: SyncFormProps) {
  const [values, setValues] = useState<SyncFormValues>(INITIAL_SYNC_FORM_VALUES);
  // 第一次按下送出之前不顯示欄位錯誤，之後隨著修改即時更新。
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);
  const mutation = useRequestSync();

  const symbols = symbolsView.kind === "ready" ? symbolsView.data : NO_SYMBOLS;
  const errors = hasTriedSubmit ? validateSyncForm(values, symbols) : {};
  const update = (patch: Partial<SyncFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setHasTriedSubmit(true);
    if (hasErrors(validateSyncForm(values, symbols))) {
      mutation.reset();
      return;
    }
    mutation.mutate(buildSyncRequest(values, symbols));
  };

  return (
    <Card className={className} isBusy={mutation.isPending} title="建立同步工作 New Sync">
      <form className="flex flex-col gap-5 px-card pb-card" noValidate onSubmit={handleSubmit}>
        <SymbolField
          error={errors.symbols}
          onRetry={onRetrySymbols}
          onToggle={(key) => update({ symbolKeys: toggleItem(values.symbolKeys, key) })}
          selectedKeys={values.symbolKeys}
          view={symbolsView}
        />
        <SyncOptionFields errors={errors} onChange={update} values={values} />
        <div>
          <Button disabled={mutation.isPending} type="submit">
            {mutation.isPending ? "送出中…" : "建立同步工作"}
          </Button>
        </div>
        {mutation.isError && <SubmitError error={toApiError(mutation.error)} title="同步請求失敗" />}
        {mutation.isSuccess && (
          <p className="text-positive-ink" role="status">
            已建立 <span className="figure">{formatCount(mutation.data.length)}</span>{" "}
            個同步工作，進度會顯示在同步工作清單。
          </p>
        )}
      </form>
    </Card>
  );
}
