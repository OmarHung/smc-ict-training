import type { Metadata } from "next";

import { KnowledgeDashboard } from "@/features/knowledge/KnowledgeDashboard";

export const metadata: Metadata = {
  title: "知識庫 Knowledge",
};

export default function KnowledgePage() {
  return <KnowledgeDashboard />;
}
