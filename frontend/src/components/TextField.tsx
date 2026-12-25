import { useId } from "react";

const INPUT_CLASSES =
  "figure w-full min-w-0 rounded-chip border border-control bg-ground px-3 text-ink aria-invalid:border-negative";

type TextFieldProps = {
  label: string;
  value: string;
  /** 欄位下方的補充說明。 */
  hint?: string;
  error?: string;
  /** 有給列數時是多行的文字框，否則是單行的輸入框。 */
  rows?: number;
  /** 手機上要跳出哪一種鍵盤；輸入的內容仍然是文字，由表單自己檢查。 */
  inputMode?: "text" | "numeric" | "decimal";
  onChange: (value: string) => void;
};

/**
 * 文字輸入（單行或多行）。說明與錯誤訊息放在標籤之外，用 `aria-describedby` 連到輸入框，
 * 欄位的名稱才不會混進說明或錯誤文字。
 */
export function TextField({
  label,
  value,
  hint,
  error,
  rows,
  inputMode = "text",
  onChange,
}: TextFieldProps) {
  const inputId = useId();
  const hintId = useId();
  const errorId = useId();
  const describedBy = [hint === undefined ? null : hintId, error === undefined ? null : errorId]
    .filter((id) => id !== null)
    .join(" ");
  const shared = {
    "aria-describedby": describedBy === "" ? undefined : describedBy,
    "aria-invalid": error !== undefined,
    id: inputId,
    spellCheck: false,
    value,
  };

  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label className="text-small text-muted" htmlFor={inputId}>
        {label}
      </label>
      {rows === undefined ? (
        <input
          {...shared}
          className={`${INPUT_CLASSES} h-control`}
          inputMode={inputMode}
          onChange={(event) => onChange(event.target.value)}
          type="text"
        />
      ) : (
        <textarea
          {...shared}
          className={`${INPUT_CLASSES} py-2`}
          onChange={(event) => onChange(event.target.value)}
          rows={rows}
        />
      )}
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
