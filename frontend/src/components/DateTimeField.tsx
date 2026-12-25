import { useId } from "react";

type DateTimeFieldProps = {
  label: string;
  value: string;
  error?: string;
  onChange: (value: string) => void;
};

/**
 * 時間輸入。瀏覽器的 `datetime-local` 沒有時區，這裡一律當成 UTC，並在標籤上標明。
 * 錯誤訊息放在標籤之外，用 `aria-describedby` 連到輸入框，欄位的名稱才不會混進錯誤文字。
 */
export function DateTimeField({ label, value, error, onChange }: DateTimeFieldProps) {
  const inputId = useId();
  const errorId = useId();

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1.5">
      <label className="text-small text-muted" htmlFor={inputId}>
        {label}
      </label>
      <input
        aria-describedby={error === undefined ? undefined : errorId}
        aria-invalid={error !== undefined}
        className="figure h-control w-full min-w-0 rounded-chip border border-control bg-ground px-3 text-ink aria-invalid:border-negative"
        id={inputId}
        onChange={(event) => onChange(event.target.value)}
        type="datetime-local"
        value={value}
      />
      {error !== undefined && (
        <span className="text-small text-negative" id={errorId} role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
