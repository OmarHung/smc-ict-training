import { Suspense } from "react";
import type { Metadata } from "next";

import { ReviewPage } from "@/features/reviews/ReviewPage";

export const metadata: Metadata = {
  title: "審查明細 Review",
};

/** 編號來自網址，是請求當下才知道的資料，所以必須在 `<Suspense>` 裡面讀取。 */
export default function Page({ params }: PageProps<"/agents/reviews/[id]">) {
  return (
    <Suspense
      fallback={
        <p className="text-muted" role="status">
          正在讀取審查…
        </p>
      }
    >
      {params.then(({ id }) => (
        <ReviewPage reviewId={id} />
      ))}
    </Suspense>
  );
}
