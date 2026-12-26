import type { Metadata } from "next";

import { ResearchDashboard } from "@/features/research/ResearchDashboard";

export const metadata: Metadata = {
  title: "策略研究 Research",
};

export default function ResearchPage() {
  return <ResearchDashboard />;
}
