import { TextField } from "@/components/TextField";
import { keepWording, type Reword } from "@/lib/wording";

import { describeNumberField, type NumberField, type NumberFieldSpec } from "./backtestFormFields";
import type { StrategyFormErrors, StrategyFormValues } from "./backtestFormValues";

export type NumberFieldsProps = {
  values: StrategyFormValues;
  errors: StrategyFormErrors;
  onChange: (field: NumberField, value: string) => void;
  /** 說明文字的用語（模擬交易把「回測」換成「模擬交易」）；沒有給時原樣顯示。 */
  reword?: Reword;
};

type NumberFieldListProps = NumberFieldsProps & {
  specs: readonly NumberFieldSpec[];
};

/** 一組數值欄位：每個欄位下方說明它的作用與可以填的範圍。內容是文字，由表單自己檢查。 */
export function NumberFields({
  specs,
  values,
  errors,
  onChange,
  reword = keepWording,
}: NumberFieldListProps) {
  return (
    <>
      {specs.map((spec) => (
        <TextField
          error={errors[spec.field]}
          hint={reword(describeNumberField(spec))}
          inputMode={spec.isInteger ? "numeric" : "decimal"}
          key={spec.field}
          label={spec.label}
          onChange={(value) => onChange(spec.field, value)}
          value={values[spec.field]}
        />
      ))}
    </>
  );
}
