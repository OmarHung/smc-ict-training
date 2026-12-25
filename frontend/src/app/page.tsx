import type { Metadata } from "next";

import { OverviewDashboard } from "@/features/dashboard/OverviewDashboard";

export const metadata: Metadata = {
  title: "總覽 Overview",
};

export default function OverviewPage() {
  return <OverviewDashboard />;
}
