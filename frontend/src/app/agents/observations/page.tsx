import type { Metadata } from "next";

import { ObservationsDashboard } from "@/features/observations/ObservationsDashboard";

export const metadata: Metadata = {
  title: "LLM 旁觀 Observations",
};

export default function ObservationsPage() {
  return <ObservationsDashboard />;
}
