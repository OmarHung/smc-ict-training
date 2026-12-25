import { formatUtcDateTime } from "@/lib/format";
import { NO_HTTP_STATUS, type ApiError } from "@/services/apiError";

import { Button } from "./Button";
import { AlertIcon } from "./icons";

type ErrorStateProps = {
  /** 哪一項資料取得失敗，例如「無法取得系統狀態」。 */
  title: string;
  error: ApiError;
  /** 最近一次成功取得資料的時間（epoch 毫秒）；從未成功過則為 null。 */
  lastSuccessAt: number | null;
  onRetry: () => void;
};

/**
 * 區塊內的錯誤狀態：說明哪裡失敗、原因、最後一次正常的時間，並提供重試。
 * 錯誤只顯示在失敗的區塊裡，不用整頁的橫幅蓋住其他內容。
 */
export function ErrorState({ title, error, lastSuccessAt, onRetry }: ErrorStateProps) {
  const reference =
    error.status === NO_HTTP_STATUS ? error.code : `${error.code} · HTTP ${error.status}`;

  return (
    <div className="flex items-start gap-2 px-card pb-card" role="status">
      <AlertIcon className="mt-0.5 flex-none text-negative" />
      <div className="flex flex-col items-start gap-1">
        <p className="font-medium text-ink">{title}</p>
        <p className="text-secondary">{error.message}</p>
        <p className="figure text-small text-muted">{reference}</p>
        {lastSuccessAt !== null && (
          <p className="text-small text-muted">
            上次成功取得：<span className="figure">{formatUtcDateTime(lastSuccessAt)}</span>
          </p>
        )}
        {/* 重試與說明文字對齊同一條左邊線。 */}
        <div className="mt-2">
          <Button onClick={onRetry} variant="text">
            重試
          </Button>
        </div>
      </div>
    </div>
  );
}
