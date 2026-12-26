import type { Metadata } from "next";

import { EvaluationsDashboard } from "@/features/evaluations/EvaluationsDashboard";

export const metadata: Metadata = {
  title: "LLM 題庫評估 Evaluations",
};

export default function EvaluationsPage() {
  return <EvaluationsDashboard />;
}
