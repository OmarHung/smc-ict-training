import { EMPTY_VALUE, formatUtcMinute } from "@/lib/format";

type TimeRangeProps = {
  start: string | null;
  end: string | null;
};

/** 一段時間區間，分成兩行顯示，表格才放得下。沒有區間（例如快照類的工作）顯示破折號。 */
export function TimeRange({ start, end }: TimeRangeProps) {
  if (start === null && end === null) {
    return <span className="text-muted">{EMPTY_VALUE}</span>;
  }
  return (
    <span className="figure block whitespace-nowrap text-secondary">
      <span className="block">{start === null ? EMPTY_VALUE : formatUtcMinute(start)}</span>
      <span className="block">
        <span className="text-muted">→ </span>
        {end === null ? EMPTY_VALUE : formatUtcMinute(end)}
      </span>
    </span>
  );
}
