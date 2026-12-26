import { Suspense } from "react";
import type { Metadata } from "next";

import { BacktestDetail } from "@/features/backtesting/BacktestDetail";

export const metadata: Metadata = {
  title: "回測明細 Backtest",
};

/**
 * 單一回測的頁面。回測的編號來自網址，是請求當下才知道的資料：
 * 在 Cache Components 之下必須在 `<Suspense>` 裡面讀取，外層的版面才能先送出。
 */
export default function BacktestPage({ params }: PageProps<"/backtests/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取回測…
        </p>
      }
    >
      {params.then(({ id }) => (
        <BacktestDetail jobId={id} />
      ))}
    </Suspense>
  );
}
