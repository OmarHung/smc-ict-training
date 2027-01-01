import type { Metadata } from "next";
import { Suspense } from "react";

import { ObservationsDashboard } from "@/features/observations/ObservationsDashboard";

export const metadata: Metadata = {
  title: "AI 旁觀模擬交易",
};

export default function ObservationsPage() {
  return (
    <Suspense fallback={<p role="status">正在讀取 AI 旁觀…</p>}>
      <ObservationsDashboard />
    </Suspense>
  );
}
