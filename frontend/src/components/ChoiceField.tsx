import { ChoiceChip } from "./ChoiceChip";
import { Field } from "./Field";

export interface ChoiceOption<Value extends string> {
  value: Value;
  label: string;
}

type ChoiceFieldProps<Value extends string> = {
  legend: string;
  name: string;
  /** `checkbox` 可以複選，`radio` 只能選一個。 */
  type: "checkbox" | "radio";
  options: readonly ChoiceOption<Value>[];
  selected: readonly Value[];
  disabled?: boolean;
  hint?: string;
  error?: string;
  onChange: (value: Value) => void;
};

/** 一組可以勾選的選項（複選或單選）。 */
export function ChoiceField<Value extends string>({
  legend,
  name,
  type,
  options,
  selected,
  disabled = false,
  hint,
  error,
  onChange,
}: ChoiceFieldProps<Value>) {
  return (
    <Field error={error} hint={hint} legend={legend}>
      <div className="flex flex-wrap gap-2">
        {options.map((option) => (
          <ChoiceChip
            checked={selected.includes(option.value)}
            disabled={disabled}
            key={option.value}
            label={option.label}
            name={name}
            onChange={() => onChange(option.value)}
            type={type}
            value={option.value}
          />
        ))}
      </div>
    </Field>
  );
}
