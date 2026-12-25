"use client";

import { useState } from "react";

import { TextField } from "@/components/TextField";
import { formatCount } from "@/lib/format";

import {
  ADVANCED_FIELDS,
  type AdvancedField,
  type AdvancedFieldSpec,
  type DatasetFormErrors,
  type DatasetFormValues,
} from "./datasetFormValues";

function describeField(spec: AdvancedFieldSpec): string {
  const range = `${formatCount(spec.min)} 到 ${formatCount(spec.max)}`;
  return `${spec.description}留白使用後端的預設值 ${formatCount(spec.defaultValue)}（可填 ${range}）。`;
}

type AdvancedSettingsProps = {
  values: DatasetFormValues;
  errors: DatasetFormErrors;
  onChange: (field: AdvancedField, value: string) => void;
};

/**
 * 進階設定：預設收合，四個參數都選填，留白的不會出現在請求裡。
 * 有欄位沒通過檢查時自動展開，錯誤訊息才看得到。
 */
export function AdvancedSettings({ values, errors, onChange }: AdvancedSettingsProps) {
  const [isOpen, setIsOpen] = useState(false);
  const hasError = ADVANCED_FIELDS.some((spec) => errors[spec.field] !== undefined);

  return (
    <details
      className="rounded-chip border border-rule"
      onToggle={(event) => setIsOpen(event.currentTarget.open)}
      open={isOpen || hasError}
    >
      <summary className="cursor-pointer px-3 py-2 text-small text-secondary hover:text-ink">
        進階設定（選填）
      </summary>
      <div className="flex flex-col gap-4 px-3 pt-1 pb-3">
        {ADVANCED_FIELDS.map((spec) => (
          <TextField
            error={errors[spec.field]}
            hint={describeField(spec)}
            inputMode={spec.isInteger ? "numeric" : "decimal"}
            key={spec.field}
            label={spec.label}
            onChange={(value) => onChange(spec.field, value)}
            value={values[spec.field]}
          />
        ))}
      </div>
    </details>
  );
}
