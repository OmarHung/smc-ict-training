import {
  listConditionFacts,
  listContextFacts,
  listHindsightFacts,
  listPlanFacts,
  listTimingFacts,
} from "@/lib/setupFacts";
import { describeDirection } from "@/lib/setupLabels";
import type { Setup } from "@/types/dataset";

import { formatPrice } from "../chartFormat";
import type { OverlayDetail } from "./overlayDetails";

/**
 * Setup 的明細，內容與資料集頁的樣本明細來自同一組清單（`lib/setupFacts`）：
 * - `rows`、`basis` 是成立當下已經知道的：時間、交易計畫（含成立時價格）、背景與條件。
 * - `hindsight` 是成立之後才發生的：標籤與失效，畫面上另外標示。
 * Setup 沒有會變動的狀態：之後發生的事都算事後資訊。
 *
 * @param precision 價格的小數位數；合約規格還沒同步時為 null，照實顯示後端回傳的數值。
 */
export function describeSetup(setup: Setup, precision: number | null): OverlayDetail {
  const price = (value: number) => formatPrice(value, precision);

  return {
    key: `setup:${setup.setup_id}`,
    concept: `Setup ${setup.definition} · ${describeDirection(setup.direction)}`,
    rows: [...listTimingFacts(setup), ...listPlanFacts(setup, price)],
    basis: [...listContextFacts(setup), ...listConditionFacts(setup)],
    status: [],
    hindsight: listHindsightFacts(setup, price),
  };
}
