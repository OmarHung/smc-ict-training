import { TextField } from "@/components/TextField";

import { describeNumberField, type NumberField, type NumberFieldSpec } from "./backtestFormFields";
import type { BacktestFormErrors, BacktestFormValues } from "./backtestFormValues";

export type NumberFieldsProps = {
  values: BacktestFormValues;
  errors: BacktestFormErrors;
  onChange: (field: NumberField, value: string) => void;
};

type NumberFieldListProps = NumberFieldsProps & {
  specs: readonly NumberFieldSpec[];
};

/** 一組數值欄位：每個欄位下方說明它的作用與可以填的範圍。內容是文字，由表單自己檢查。 */
export function NumberFields({ specs, values, errors, onChange }: NumberFieldListProps) {
  return (
    <>
      {specs.map((spec) => (
        <TextField
          error={errors[spec.field]}
          hint={describeNumberField(spec)}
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
