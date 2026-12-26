import type { Metadata } from "next";

import { TrainingDashboard } from "@/features/training/TrainingDashboard";

export const metadata: Metadata = {
  title: "模型訓練 Model Training",
};

export default function TrainingPage() {
  return <TrainingDashboard />;
}
