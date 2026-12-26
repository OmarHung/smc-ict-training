import { Button } from "@/components/Button";
import { Field } from "@/components/Field";
import { SelectField } from "@/components/SelectField";
import { TextField } from "@/components/TextField";
import type { ResourceView } from "@/lib/resourceView";
import type { Model } from "@/types/training";

import {
  aiFilterModelField,
  aiFilterThresholdField,
  describeModelOption,
  describeThreshold,
  findModel,
  type AiFilterErrors,
  type AiFilterValues,
} from "./aiFilterValues";

const LEGEND = "AI 過濾（選填）";
const NO_MODELS: readonly Model[] = [];

type FilterPatch = Partial<Pick<AiFilterValues, "modelId" | "threshold">>;

function describeFilters(maxFilters: number): string {
  return (
    `每個模型各自加上門檻、各自與純規則策略比較（最多 ${maxFilters} 個）。` +
    "模型的分數只是多一道門檻：分數低於門檻、或算不出分數的 Setup 不交易。" +
    "模型只能用在它訓練時的那一種輸入上，不符合時後端會拒絕這個回測。"
  );
}

type FilterRowProps = {
  /** 第幾列（從 1 開始），用來分辨各列的欄位。 */
  position: number;
  filter: AiFilterValues;
  models: readonly Model[];
  errors: AiFilterErrors;
  onChange: (key: string, patch: FilterPatch) => void;
  onRemove: (key: string) => void;
};

/** 一個 AI 過濾：選模型、填門檻。門檻的說明跟著選的那一種模型改變。 */
function FilterRow({ position, filter, models, errors, onChange, onRemove }: FilterRowProps) {
  const model = findModel(models, filter.modelId);

  return (
    <div className="flex flex-col gap-3 rounded-chip border border-rule px-3 py-3">
      <SelectField
        emptyLabel="請選擇模型"
        error={errors[aiFilterModelField(filter.key)]}
        label={`AI 過濾 ${position} 的模型`}
        onChange={(modelId) => onChange(filter.key, { modelId })}
        options={models.map((option) => ({
          value: option.id,
          label: describeModelOption(option),
        }))}
        // 選的模型已經不在清單裡時，選單回到「沒有選」，不顯示對不上的值。
        value={model === null ? "" : model.id}
      />
      <TextField
        error={errors[aiFilterThresholdField(filter.key)]}
        hint={describeThreshold(model)}
        inputMode="decimal"
        label={`AI 過濾 ${position} 的門檻`}
        onChange={(threshold) => onChange(filter.key, { threshold })}
        value={filter.threshold}
      />
      <div>
        <Button onClick={() => onRemove(filter.key)} variant="text">
          移除 AI 過濾 {position}
        </Button>
      </div>
    </div>
  );
}

type ModelsStatusProps = {
  view: ResourceView<readonly Model[]>;
  onRetry: () => void;
};

/** 模型清單還沒有回來、取不到、或是空的時候的說明；有模型可以選時不顯示。 */
function ModelsStatus({ view, onRetry }: ModelsStatusProps) {
  if (view.kind === "loading") {
    return (
      <p className="text-muted" role="status">
        正在讀取模型清單…
      </p>
    );
  }
  if (view.kind === "error") {
    return (
      <>
        <p className="text-secondary" role="status">
          無法載入模型清單 <span className="figure text-muted">({view.error.code})</span>
        </p>
        <div>
          <Button onClick={onRetry} variant="text">
            重試
          </Button>
        </div>
      </>
    );
  }
  if (view.data.length === 0) {
    return <p className="text-muted">還沒有任何模型：先在模型訓練頁訓練一個，才能加上 AI 過濾。</p>;
  }
  return null;
}

type AiFilterFieldsProps = {
  filters: readonly AiFilterValues[];
  /** 可以選的模型（`GET /api/v1/models`）。 */
  modelsView: ResourceView<readonly Model[]>;
  /** 最多幾個（`GET /backtests/options` 的 `limits.max_ai_filters`）。 */
  maxFilters: number;
  /** 這一區的說明；沒有給時是回測的說明（每個模型各自與純規則策略比較）。 */
  hint?: string;
  errors: AiFilterErrors;
  onAdd: () => void;
  onRemove: (key: string) => void;
  onChange: (key: string, patch: FilterPatch) => void;
  onRetryModels: () => void;
};

/**
 * AI 過濾：在純規則策略之外，另外跑「規則 + 模型門檻」的策略來比較。
 * 模型選項完全來自後端；取不到就說取不到（可以重試），不提供寫死的選項，表單的其他部分照常可以送出。
 */
export function AiFilterFields({
  filters,
  modelsView,
  maxFilters,
  hint = describeFilters(maxFilters),
  errors,
  onAdd,
  onRemove,
  onChange,
  onRetryModels,
}: AiFilterFieldsProps) {
  const models = modelsView.kind === "ready" ? modelsView.data : NO_MODELS;
  const isFull = filters.length >= maxFilters;

  return (
    <Field error={errors.aiFilters} hint={hint} legend={LEGEND}>
      {filters.map((filter, index) => (
        <FilterRow
          errors={errors}
          filter={filter}
          key={filter.key}
          models={models}
          onChange={onChange}
          onRemove={onRemove}
          position={index + 1}
        />
      ))}
      <ModelsStatus onRetry={onRetryModels} view={modelsView} />
      {models.length > 0 && (
        <div>
          <Button disabled={isFull} onClick={onAdd} variant="text">
            {isFull ? `已達上限（最多 ${maxFilters} 個）` : "新增 AI 過濾"}
          </Button>
        </div>
      )}
    </Field>
  );
}
