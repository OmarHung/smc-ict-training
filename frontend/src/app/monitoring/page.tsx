import type { Metadata } from "next";

import { MonitoringDashboard } from "@/features/monitoring/MonitoringDashboard";

export const metadata: Metadata = {
  title: "監控 Monitoring",
};

export default function MonitoringPage() {
  return <MonitoringDashboard />;
}
