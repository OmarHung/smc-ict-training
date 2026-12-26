import type { Metadata } from "next";

import { MemoryDashboard } from "@/features/memory/MemoryDashboard";

export const metadata: Metadata = {
  title: "交易記憶 Memory",
};

export default function MemoryPage() {
  return <MemoryDashboard />;
}
