import { keepWording } from "@/lib/wording";

import { COST_FIELDS } from "./backtestFormFields";
import { NumberFields, type NumberFieldsProps } from "./NumberFields";

const COST_RULE =
  "回測一定包含交易成本：吃單手續費必須大於 0，滑價與點差不可以都是 0。這些預設值是保守的起點，不是任何交易所的報價，請依實際費率調整。";

/**
 * 交易成本：掛單 / 吃單手續費、滑價與點差。
 * 回測一定包含交易成本，這裡先說清楚規則，使用者不必等送出才知道不能填 0。
 */
export function CostFields({ values, errors, onChange, reword = keepWording }: NumberFieldsProps) {
  return (
    <fieldset className="flex min-w-0 flex-col gap-4">
      <legend className="mb-2 text-small text-muted">交易成本 Costs</legend>
      <p className="text-small text-secondary">{reword(COST_RULE)}</p>
      <NumberFields
        errors={errors}
        onChange={onChange}
        reword={reword}
        specs={COST_FIELDS}
        values={values}
      />
    </fieldset>
  );
}
