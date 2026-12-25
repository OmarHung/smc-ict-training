import { describeErrorDetails } from "@/lib/errorDetails";
import { NO_HTTP_STATUS, type ApiError } from "@/services/apiError";

import { AlertIcon } from "./icons";

type SubmitErrorProps = {
  /** 哪一個操作失敗，例如「同步請求失敗」。 */
  title: string;
  error: ApiError;
};

/**
 * 表單送出後，後端（或 proxy）回報錯誤時，把 envelope 裡的錯誤內容原樣顯示出來：
 * 訊息、參數驗證的明細，以及錯誤代碼與 HTTP 狀態。
 * 標題只說請求失敗，不替後端下結論（例如派送失敗時資料其實已經建立）。
 */
export function SubmitError({ title, error }: SubmitErrorProps) {
  const reference =
    error.status === NO_HTTP_STATUS ? error.code : `${error.code} · HTTP ${error.status}`;
  const details = describeErrorDetails(error.details);

  return (
    <div className="flex items-start gap-2" role="alert">
      <AlertIcon className="mt-0.5 flex-none text-negative" />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-medium text-ink">{title}</p>
        <p className="break-words text-secondary">{error.message}</p>
        {details.length > 0 && (
          <ul className="text-small break-words text-secondary">
            {details.map((detail) => (
              <li key={detail}>{detail}</li>
            ))}
          </ul>
        )}
        <p className="figure text-small text-muted">{reference}</p>
      </div>
    </div>
  );
}
