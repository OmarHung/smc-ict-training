import { ChoiceField } from "@/components/ChoiceField";
import type { BacktestOptions } from "@/types/backtest";

import {
  findSmallestDefinition,
  type StrategyFormErrors,
  type StrategyFormValues,
} from "./backtestFormValues";
import { describeEntryOrder, describeEntryOrderPurpose } from "./backtestLabels";

const TIMEFRAME_RULE = "用哪個時間框架的 K 線撮合；不可以大於所選 Setup 定義裡最小的時間框架。";

/** 撮合時間框架的說明：選了定義之後，直接說最大可以選到哪一個。 */
function describeTimeframeLimit(values: StrategyFormValues, options: BacktestOptions): string {
  const smallest = findSmallestDefinition(values, options);
  if (smallest === null) {
    return TIMEFRAME_RULE;
  }
  return `${TIMEFRAME_RULE}目前所選定義裡最小的是 ${smallest.timeframe}（${smallest.name}）。`;
}

/** 每一種進場方式實際怎麼下單；後端新增、前端還不認得的方式沒有說明。 */
function describeEntryOrders(options: BacktestOptions): string | undefined {
  const purposes = options.entry_orders.flatMap((order) => {
    const purpose = describeEntryOrderPurpose(order);
    return purpose === null ? [] : [`${describeEntryOrder(order)}：${purpose}`];
  });
  return purposes.length === 0 ? undefined : `${purposes.join("；")}。`;
}

type ExecutionFieldsProps = {
  options: BacktestOptions;
  values: StrategyFormValues;
  errors: StrategyFormErrors;
  onChange: (patch: Partial<StrategyFormValues>) => void;
};

/** 撮合的方式：用哪個時間框架的 K 線，以及進場單怎麼下。選項都來自後端。 */
export function ExecutionFields({ options, values, errors, onChange }: ExecutionFieldsProps) {
  return (
    <>
      <ChoiceField
        error={errors.executionTimeframe}
        hint={describeTimeframeLimit(values, options)}
        legend="撮合時間框架 execution.timeframe"
        name="backtest-execution-timeframe"
        onChange={(executionTimeframe) => onChange({ executionTimeframe })}
        options={options.execution_timeframes.map((timeframe) => ({
          value: timeframe,
          label: timeframe,
        }))}
        selected={[values.executionTimeframe]}
        type="radio"
      />
      <ChoiceField
        error={errors.entryOrder}
        hint={describeEntryOrders(options)}
        legend="進場方式 execution.entry_order"
        name="backtest-entry-order"
        onChange={(entryOrder) => onChange({ entryOrder })}
        options={options.entry_orders.map((order) => ({
          value: order,
          label: describeEntryOrder(order),
        }))}
        selected={[values.entryOrder]}
        type="radio"
      />
    </>
  );
}
