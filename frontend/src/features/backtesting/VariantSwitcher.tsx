import { Card } from "@/components/Card";
import { ChoiceField } from "@/components/ChoiceField";
import type { BacktestResultSummary } from "@/types/backtest";

const HINT = "下面的績效報告、權益曲線、交易明細與分組績效，都是選到的這個策略的。";

type VariantSwitcherProps = {
  results: readonly Pick<BacktestResultSummary, "variant" | "label">[];
  /** 目前看的策略（`variant`）。 */
  selected: string;
  onChange: (variant: string) => void;
};

/** 切換要看哪個策略：基準（純規則），或某一個加上模型門檻的策略。 */
export function VariantSwitcher({ results, selected, onChange }: VariantSwitcherProps) {
  return (
    <Card title="檢視的策略 Strategy">
      <div className="px-card pb-card">
        <ChoiceField
          hint={HINT}
          legend="策略"
          name="backtest-variant"
          onChange={onChange}
          options={results.map((result) => ({ value: result.variant, label: result.label }))}
          selected={[selected]}
          type="radio"
        />
      </div>
    </Card>
  );
}
