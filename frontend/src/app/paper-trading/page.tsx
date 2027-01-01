import type { Metadata } from "next";
import { Suspense } from "react";

import { PaperTradingDashboard } from "@/features/paperTrading/PaperTradingDashboard";

export const metadata: Metadata = {
  title: "模擬交易 Paper Trading",
};

export default function PaperTradingPage() {
  return (
    <Suspense fallback={<p role="status">正在讀取模擬交易帳戶…</p>}>
      <PaperTradingDashboard />
    </Suspense>
  );
}
