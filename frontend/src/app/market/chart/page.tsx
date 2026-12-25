import type { Metadata } from "next";

import { MarketChart } from "@/features/chart/MarketChart";

export const metadata: Metadata = {
  title: "K 線圖 Chart",
};

export default function MarketChartPage() {
  return <MarketChart />;
}
