import type { StatusTone } from "@/lib/status";

/** 淡色底配上同色系的文字；不使用飽和底色加白字。 */
const TONE_CLASSES: Record<StatusTone, string> = {
  positive: "bg-positive-bg text-positive-ink",
  warning: "bg-warning-bg text-warning",
  negative: "bg-negative-bg text-negative",
  neutral: "bg-raised text-secondary",
  muted: "bg-raised text-muted",
};

type StatusBadgeProps = {
  label: string;
  tone: StatusTone;
};

/** 狀態標籤。狀態同時用文字與顏色表達，不單靠顏色。 */
export function StatusBadge({ label, tone }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex h-5 flex-none items-center gap-1.5 rounded-chip px-2 text-small font-medium whitespace-nowrap ${TONE_CLASSES[tone]}`}
    >
      <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
      {label}
    </span>
  );
}
