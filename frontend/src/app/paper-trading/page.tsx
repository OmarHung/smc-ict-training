import type { Metadata } from "next";

import { PaperTradingDashboard } from "@/features/paperTrading/PaperTradingDashboard";

export const metadata: Metadata = {
  title: "模擬交易 Paper Trading",
};

export default function PaperTradingPage() {
  return <PaperTradingDashboard />;
}
