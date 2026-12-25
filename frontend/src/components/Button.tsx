import type { ReactNode } from "react";

type ButtonVariant = "outline" | "text";

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  // 外框比結構線亮一階，不需要填色也看得出可以點擊。
  outline:
    "h-control rounded-control border border-control px-4 text-ink hover:border-muted active:bg-raised",
  text: "text-ink underline decoration-control underline-offset-4 hover:decoration-ink",
};

type ButtonProps = {
  variant?: ButtonVariant;
  onClick: () => void;
  children: ReactNode;
};

export function Button({ variant = "outline", onClick, children }: ButtonProps) {
  return (
    <button
      className={`inline-flex flex-none cursor-pointer items-center gap-2 text-body font-medium whitespace-nowrap transition-colors ${VARIANT_CLASSES[variant]}`}
      onClick={onClick}
      type="button"
    >
      {children}
    </button>
  );
}
