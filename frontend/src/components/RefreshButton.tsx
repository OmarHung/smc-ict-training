import { Button } from "./Button";
import { RefreshIcon } from "./icons";

type RefreshButtonProps = {
  disabled?: boolean;
  onClick: () => void;
};

/** 頁面標題列的「重新整理」：重新向後端取得這一頁的資料。 */
export function RefreshButton({ disabled = false, onClick }: RefreshButtonProps) {
  return (
    <Button disabled={disabled} onClick={onClick}>
      <RefreshIcon className="flex-none" />
      重新整理
    </Button>
  );
}
