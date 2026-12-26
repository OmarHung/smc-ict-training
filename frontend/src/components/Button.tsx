import type { ReactNode, Ref } from "react";

type ButtonVariant = "outline" | "text";

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  // 外框比結構線亮一階，不需要填色也看得出可以點擊。
  outline:
    "h-control rounded-control border border-control px-4 text-ink hover:border-muted active:bg-raised disabled:border-border disabled:hover:border-border",
  text: "text-ink underline decoration-control underline-offset-4 hover:decoration-ink disabled:hover:decoration-control",
};

type ButtonProps = {
  variant?: ButtonVariant;
  /** 表單的送出按鈕用 `submit`，由表單的 onSubmit 處理，不需要 onClick。 */
  type?: "button" | "submit";
  disabled?: boolean;
  onClick?: () => void;
  /** 需要把鍵盤焦點移到這個按鈕上時用（例如確認流程）。 */
  ref?: Ref<HTMLButtonElement>;
  /** 同一頁有好幾個相同文字的按鈕時，用來說明是哪一個；要以看得到的文字開頭。 */
  "aria-label"?: string;
  children: ReactNode;
};

export function Button({
  variant = "outline",
  type = "button",
  disabled = false,
  onClick,
  ref,
  "aria-label": ariaLabel,
  children,
}: ButtonProps) {
  return (
    <button
      aria-label={ariaLabel}
      className={`inline-flex flex-none cursor-pointer items-center gap-2 text-body font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:text-muted ${VARIANT_CLASSES[variant]}`}
      disabled={disabled}
      onClick={onClick}
      ref={ref}
      type={type}
    >
      {children}
    </button>
  );
}
