"use client"; // Error boundary 必須是 Client Component

import { Button } from "@/components/Button";
import { toApiError } from "@/services/apiError";

type ErrorPageProps = {
  error: unknown;
  retry: () => void;
};

/** 頁面渲染時發生未預期錯誤的畫面。外框（側邊欄、狀態列）會保留。 */
export default function ErrorPage({ error, retry }: ErrorPageProps) {
  const { message } = toApiError(error);

  return (
    <div className="flex flex-col items-start gap-3" role="alert">
      <h1 className="text-title font-semibold">頁面發生錯誤</h1>
      <p className="text-secondary">{message}</p>
      <Button onClick={retry}>重新載入這個頁面</Button>
    </div>
  );
}
