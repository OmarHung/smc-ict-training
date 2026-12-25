import type { Metadata } from "next";

import { AnalysisDashboard } from "@/features/analysis/AnalysisDashboard";

export const metadata: Metadata = {
  title: "SMC / ICT 分析 Analysis",
};

export default function AnalysisPage() {
  return <AnalysisDashboard />;
}
