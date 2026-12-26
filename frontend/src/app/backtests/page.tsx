import type { Metadata } from "next";

import { BacktestsDashboard } from "@/features/backtesting/BacktestsDashboard";

export const metadata: Metadata = {
  title: "回測 Backtests",
};

export default function BacktestsPage() {
  return <BacktestsDashboard />;
}
