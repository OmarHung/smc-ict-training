import type { ReactNode } from "react";

type FieldProps = {
  legend: string;
  /** 欄位下方的補充說明。 */
  hint?: string;
  error?: string;
  children: ReactNode;
};

/** 一組相關的控制項：標題、控制項、說明，以及檢查沒過時的錯誤訊息。 */
export function Field({ legend, hint, error, children }: FieldProps) {
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="mb-2 text-small text-muted">{legend}</legend>
      {children}
      {hint !== undefined && <p className="text-small text-muted">{hint}</p>}
      {error !== undefined && (
        <p className="text-small text-negative" role="alert">
          {error}
        </p>
      )}
    </fieldset>
  );
}
