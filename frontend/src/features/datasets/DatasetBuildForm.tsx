"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { DateTimeField } from "@/components/DateTimeField";
import { SubmitError } from "@/components/SubmitError";
import { SymbolField } from "@/components/SymbolField";
import { TextField } from "@/components/TextField";
import { useRequestDatasetBuild } from "@/hooks/useRequestDatasetBuild";
import { toggleItem } from "@/lib/collections";
import { shortRunId } from "@/lib/format";
import { hasErrors } from "@/lib/formInput";
import type { ResourceView } from "@/lib/resourceView";
import { DATASET_STATUS_PRESENTATION } from "@/lib/status";
import { toApiError } from "@/services/apiError";
import type { DatasetVersion, SetupDefinition } from "@/types/dataset";
import type { MarketSymbol } from "@/types/market";

import { AdvancedSettings } from "./AdvancedSettings";
import {
  buildDatasetRequest,
  INITIAL_DATASET_FORM_VALUES,
  validateDatasetForm,
  type AdvancedField,
  type DatasetFormErrors,
  type DatasetFormValues,
} from "./datasetFormValues";
import { describeVersion } from "./datasets";
import { DefinitionField } from "./DefinitionField";

const NO_SYMBOLS: readonly MarketSymbol[] = [];
const NO_DEFINITIONS: readonly SetupDefinition[] = [];

const DESCRIPTION_ROWS = 2;

type FieldGroupProps = {
  values: DatasetFormValues;
  errors: DatasetFormErrors;
  onChange: (patch: Partial<DatasetFormValues>) => void;
};

/** 資料集的名稱與說明。 */
function IdentityFields({ values, errors, onChange }: FieldGroupProps) {
  return (
    <>
      <TextField
        error={errors.name}
        hint="同名的資料集已經存在時，建立的是它的下一個版本。"
        label="名稱"
        onChange={(name) => onChange({ name })}
        value={values.name}
      />
      <TextField
        error={errors.description}
        label="說明（選填）"
        onChange={(description) => onChange({ description })}
        rows={DESCRIPTION_ROWS}
        value={values.description}
      />
    </>
  );
}

/** 只收成立時間落在這段範圍內的 Setup。 */
function RangeFields({ values, errors, onChange }: FieldGroupProps) {
  return (
    <div className="flex flex-col gap-2">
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
      <p className="text-small text-muted">
        只收成立時間落在這段範圍內的 Setup。建置只使用資料庫裡已有的 K 線，不會自動下載資料。
      </p>
    </div>
  );
}

/** 後端建立了哪一個版本：名稱、版本、狀態與編號，方便在版本清單裡找到它。 */
function CreatedVersion({ version }: { version: DatasetVersion }) {
  const status = DATASET_STATUS_PRESENTATION[version.status].label;

  return (
    <p className="text-positive-ink" role="status">
      已建立 <span className="figure">{describeVersion(version)}</span>（{status} ·{" "}
      <span className="figure">{shortRunId(version.id)}</span>），進度會顯示在版本清單。
    </p>
  );
}

/** 表單的狀態：欄位的值、欄位的錯誤，以及送出。 */
function useDatasetForm(
  symbols: readonly MarketSymbol[],
  definitions: readonly SetupDefinition[],
) {
  const [values, setValues] = useState<DatasetFormValues>(INITIAL_DATASET_FORM_VALUES);
  // 第一次按下送出之前不顯示欄位錯誤，之後隨著修改即時更新。
  const [hasTriedSubmit, setHasTriedSubmit] = useState(false);
  const mutation = useRequestDatasetBuild();

  const errors = hasTriedSubmit ? validateDatasetForm(values, symbols) : {};
  const update = (patch: Partial<DatasetFormValues>) =>
    setValues((current) => ({ ...current, ...patch }));
  const updateAdvanced = (field: AdvancedField, value: string) =>
    setValues((current) => ({ ...current, [field]: value }));

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setHasTriedSubmit(true);
    if (hasErrors(validateDatasetForm(values, symbols))) {
      mutation.reset();
      return;
    }
    mutation.mutate(buildDatasetRequest(values, symbols, definitions));
  };

  return { values, errors, mutation, update, updateAdvanced, handleSubmit };
}

type DatasetBuildFormProps = {
  symbolsView: ResourceView<readonly MarketSymbol[]>;
  definitionsView: ResourceView<readonly SetupDefinition[]>;
  onRetrySymbols: () => void;
  onRetryDefinitions: () => void;
  className?: string;
};

/**
 * 建立資料集版本的表單。送出後由後端在背景建置；
 * 成功時說明建立了哪一個版本，失敗時原樣顯示後端回報的錯誤。
 * 沒有填的欄位不會送出，由後端使用預設值。
 */
export function DatasetBuildForm({
  symbolsView,
  definitionsView,
  onRetrySymbols,
  onRetryDefinitions,
  className,
}: DatasetBuildFormProps) {
  const symbols = symbolsView.kind === "ready" ? symbolsView.data : NO_SYMBOLS;
  const definitions = definitionsView.kind === "ready" ? definitionsView.data : NO_DEFINITIONS;
  const form = useDatasetForm(symbols, definitions);
  const { values, errors, mutation, update } = form;

  return (
    <Card className={className} isBusy={mutation.isPending} title="建立資料集 New Dataset">
      <form className="flex flex-col gap-5 px-card pb-card" noValidate onSubmit={form.handleSubmit}>
        <IdentityFields errors={errors} onChange={update} values={values} />
        <SymbolField
          error={errors.symbols}
          onRetry={onRetrySymbols}
          onToggle={(key) => update({ symbolKeys: toggleItem(values.symbolKeys, key) })}
          selectedKeys={values.symbolKeys}
          view={symbolsView}
        />
        <RangeFields errors={errors} onChange={update} values={values} />
        <DefinitionField
          error={errors.definitions}
          onRetry={onRetryDefinitions}
          onToggle={(name) => update({ definitions: toggleItem(values.definitions, name) })}
          selected={values.definitions}
          view={definitionsView}
        />
        <AdvancedSettings errors={errors} onChange={form.updateAdvanced} values={values} />
        <div>
          <Button disabled={mutation.isPending} type="submit">
            {mutation.isPending ? "送出中…" : "建立資料集"}
          </Button>
        </div>
        {mutation.isError && (
          <SubmitError error={toApiError(mutation.error)} title="建立資料集的請求失敗" />
        )}
        {mutation.isSuccess && <CreatedVersion version={mutation.data} />}
      </form>
    </Card>
  );
}
