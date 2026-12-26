import type { Metadata } from "next";

import { ReviewsDashboard } from "@/features/reviews/ReviewsDashboard";

export const metadata: Metadata = {
  title: "LLM 審查 Reviews",
};

export default function ReviewsPage() {
  return <ReviewsDashboard />;
}
