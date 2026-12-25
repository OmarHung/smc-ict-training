import { Button } from "@/components/Button";
import { formatCount } from "@/lib/format";

/** 只留下最前面的 `limit` 筆；`isShowingAll` 為 true 時全部保留。 */
export function limitRows<Row>(
  rows: readonly Row[],
  limit: number,
  isShowingAll: boolean,
): readonly Row[] {
  return isShowingAll ? rows : rows.slice(0, limit);
}

type RowLimitToggleProps = {
  total: number;
  limit: number;
  isShowingAll: boolean;
  onToggle: () => void;
};

/** 清單比預設顯示的筆數多時，放在卡片底部的展開 / 收合。 */
export function RowLimitToggle({ total, limit, isShowingAll, onToggle }: RowLimitToggleProps) {
  if (total <= limit) {
    return null;
  }
  return (
    <div className="border-t border-rule px-card py-3">
      <Button onClick={onToggle} variant="text">
        {isShowingAll ? `只顯示最近 ${formatCount(limit)} 筆` : `顯示全部 ${formatCount(total)} 筆`}
      </Button>
    </div>
  );
}
