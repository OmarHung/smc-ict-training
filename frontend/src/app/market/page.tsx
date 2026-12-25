import type { Metadata } from "next";

import { MarketDataDashboard } from "@/features/market/MarketDataDashboard";

export const metadata: Metadata = {
  title: "資料收集 Collection",
};

export default function MarketDataPage() {
  return <MarketDataDashboard />;
}
