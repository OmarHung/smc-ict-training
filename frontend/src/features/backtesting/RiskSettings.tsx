"use client";

import { useState } from "react";

import { RISK_LIMIT_FIELDS } from "./backtestFormFields";
import { NumberFields, type NumberFieldsProps } from "./NumberFields";

/**
 * 進階設定：帳戶層級的風險限制。預設收合，欄位一開始是後端的預設值；
 * 除了最大槓桿，留白表示不限制。有欄位沒通過檢查時自動展開，錯誤訊息才看得到。
 */
export function RiskSettings({ values, errors, onChange }: NumberFieldsProps) {
  const [isOpen, setIsOpen] = useState(false);
  const hasError = RISK_LIMIT_FIELDS.some((spec) => errors[spec.field] !== undefined);

  return (
    <details
      className="rounded-chip border border-rule"
      onToggle={(event) => setIsOpen(event.currentTarget.open)}
      open={isOpen || hasError}
    >
      <summary className="cursor-pointer px-3 py-2 text-small text-secondary hover:text-ink">
        進階設定：風險限制
      </summary>
      <div className="flex flex-col gap-4 px-3 pt-1 pb-3">
        <p className="text-small text-muted">
          帳戶層級的風險限制，一開始是後端的預設值。除了最大槓桿，每一項留白都表示不限制。
        </p>
        <NumberFields
          errors={errors}
          onChange={onChange}
          specs={RISK_LIMIT_FIELDS}
          values={values}
        />
      </div>
    </details>
  );
}
