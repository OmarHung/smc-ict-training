import type { FieldErrors } from "@/lib/formInput";
import type { BacktestMetrics, MetricRatio } from "@/types/backtest";

const BACKTEST_WORD = /回測/g;
const PAPER_WORD = "模擬交易";

/**
 * 把沿用自回測的說明文字換成模擬交易的用語：撮合與成本的規則相同，但這一頁不是回測。
 * 後端對模擬交易的訊息也是這樣換的（backend/app/services/paper_api.py）。
 */
export function toPaperWording(text: string): string {
  return text.replace(BACKTEST_WORD, PAPER_WORD);
}

/** 比值算不出來的原因換成模擬交易的用語；數值不變。 */
function rewordRatio(ratio: MetricRatio | null): MetricRatio | null {
  if (ratio === null || ratio.reason === null) {
    return ratio;
  }
  return { ...ratio, reason: toPaperWording(ratio.reason) };
}

/**
 * 績效報告裡後端寫的文字（Sharpe / Sortino / Calmar 與其他指標算不出來的原因、提醒）都換成模擬交易的用語。
 * 後端自己也會換；這裡再換一次，舊的報告或後端漏掉的文字也不會在模擬交易頁出現「回測」。數字一律不動。
 */
export function toPaperMetrics(metrics: BacktestMetrics): BacktestMetrics {
  const { unavailable, warnings } = metrics;
  return {
    ...metrics,
    sharpe: rewordRatio(metrics.sharpe),
    sortino: rewordRatio(metrics.sortino),
    calmar: rewordRatio(metrics.calmar),
    unavailable:
      unavailable === null
        ? null
        : Object.fromEntries(
            Object.entries(unavailable).map(([metric, reason]) => [metric, toPaperWording(reason)]),
          ),
    warnings: warnings === null ? null : warnings.map(toPaperWording),
  };
}

/** 清單裡每一項的名稱都換成模擬交易的用語；其他內容不變。 */
export function rewordLabels<Item extends { label: string }>(items: readonly Item[]): Item[] {
  return items.map((item) => ({ ...item, label: toPaperWording(item.label) }));
}

/** 表單每個欄位的錯誤訊息都換成模擬交易的用語。 */
export function rewordErrors<Field extends string>(errors: FieldErrors<Field>): FieldErrors<Field> {
  const entries = Object.entries<string | undefined>(errors).map(([field, message]) => [
    field,
    message === undefined ? message : toPaperWording(message),
  ]);
  return Object.fromEntries(entries) as FieldErrors<Field>;
}
