import type { Metadata } from "next";

import { DatasetsDashboard } from "@/features/datasets/DatasetsDashboard";

export const metadata: Metadata = {
  title: "資料集 Datasets",
};

export default function DatasetsPage() {
  return <DatasetsDashboard />;
}
