"use client";

import { useState } from "react";

import { TextField } from "@/components/TextField";
import type { AlgorithmOption } from "@/types/training";

import {
  describeParamRange,
  paramField,
  type TrainingFormErrors,
  type TrainingFormValues,
} from "./trainingFormValues";

/** 後端用來表示「整數」的超參數種類。 */
const INTEGER_KIND = "integer";

type HyperparameterFieldsProps = {
  algorithm: AlgorithmOption;
  values: Pick<TrainingFormValues, "params">;
  errors: TrainingFormErrors;
  onChange: (name: string, value: string) => void;
};

/**
 * 選的演算法的超參數：名稱、預設值與範圍都來自 `/api/v1/training/options`。
 * 預設收合，全部選填，留白的不會出現在請求裡；有欄位沒通過檢查時自動展開，錯誤訊息才看得到。
 */
export function HyperparameterFields({
  algorithm,
  values,
  errors,
  onChange,
}: HyperparameterFieldsProps) {
  const [isOpen, setIsOpen] = useState(false);
  const hasError = algorithm.params.some((param) => errors[paramField(param.name)] !== undefined);

  if (algorithm.params.length === 0) {
    return <p className="text-small text-muted">這個演算法沒有可以調整的超參數。</p>;
  }

  return (
    <details
      className="rounded-chip border border-rule"
      onToggle={(event) => setIsOpen(event.currentTarget.open)}
      open={isOpen || hasError}
    >
      <summary className="cursor-pointer px-3 py-2 text-small text-secondary hover:text-ink">
        超參數 Hyperparameters（選填）
      </summary>
      <div className="flex flex-col gap-4 px-3 pt-1 pb-3">
        {algorithm.params.map((param) => (
          <TextField
            error={errors[paramField(param.name)]}
            hint={describeParamRange(param)}
            inputMode={param.kind === INTEGER_KIND ? "numeric" : "decimal"}
            key={param.name}
            label={param.name}
            onChange={(value) => onChange(param.name, value)}
            value={values.params[param.name] ?? ""}
          />
        ))}
      </div>
    </details>
  );
}
