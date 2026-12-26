import { useId } from "react";

export interface SelectOption<Value extends string> {
  value: Value;
  label: string;
}

type SelectFieldProps<Value extends string> = {
  label: string;
  /** 目前的選擇；空字串表示沒有選（第一個選項）。 */
  value: Value | "";
  /** 沒有選的時候顯示的文字，例如「全部」。 */
  emptyLabel: string;
  options: readonly SelectOption<Value>[];
  /** 欄位下方的補充說明。 */
  hint?: string;
  error?: string;
  onChange: (value: Value | "") => void;
};

/**
 * 下拉選單：第一個選項代表「沒有選」，其餘的選項由呼叫端提供。
 * 說明與錯誤訊息放在標籤之外，用 `aria-describedby` 連到選單，欄位的名稱才不會混進說明或錯誤文字。
 */
export function SelectField<Value extends string>({
  label,
  value,
  emptyLabel,
  options,
  hint,
  error,
  onChange,
}: SelectFieldProps<Value>) {
  const hintId = useId();
  const errorId = useId();
  const describedBy = [hint === undefined ? null : hintId, error === undefined ? null : errorId]
    .filter((id) => id !== null)
    .join(" ");
  // 選單的值是字串；只接受選項裡有的值，其他一律當成沒有選。
  const resolve = (raw: string): Value | "" =>
    options.find((option) => option.value === raw)?.value ?? "";

  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label className="flex min-w-0 flex-col">
        <span className="mb-2 text-small text-muted">{label}</span>
        <select
          aria-describedby={describedBy === "" ? undefined : describedBy}
          aria-invalid={error !== undefined}
          className="figure h-control cursor-pointer rounded-chip border border-control bg-ground px-3 text-ink hover:border-muted aria-invalid:border-negative"
          onChange={(event) => onChange(resolve(event.target.value))}
          value={value}
        >
          <option value="">{emptyLabel}</option>
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>
      {hint !== undefined && (
        <p className="text-small text-muted" id={hintId}>
          {hint}
        </p>
      )}
      {error !== undefined && (
        <span className="text-small break-words text-negative" id={errorId} role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
