import { describe, expect, test } from "vitest";

import {
  ACCOUNT_FIELDS,
  COST_FIELDS,
  describeFieldRange,
  describeNumberField,
  MAX_COST_PCT,
  NUMBER_FIELD_SPECS,
  NUMBER_FIELDS,
  parseNumberField,
  RISK_LIMIT_FIELDS,
  validateNumberField,
} from "./backtestFormFields";

const MAKER = NUMBER_FIELD_SPECS.makerFeePct;
const TAKER = NUMBER_FIELD_SPECS.takerFeePct;
const MAX_LEVERAGE = NUMBER_FIELD_SPECS.maxLeverage;
const MAX_DRAWDOWN = NUMBER_FIELD_SPECS.maxDrawdownPct;
const MAX_OPEN_POSITIONS = NUMBER_FIELD_SPECS.maxOpenPositions;

describe("the number fields of the backtest form", () => {
  test("lists the cost, account and risk fields in the order the form shows them", () => {
    expect(NUMBER_FIELDS.map((spec) => spec.field)).toEqual([
      "makerFeePct",
      "takerFeePct",
      "slippagePct",
      "spreadPct",
      "initialEquity",
      "leverage",
      "riskPct",
      "maxLeverage",
      "maxDailyLossPct",
      "maxDrawdownPct",
      "maxOpenPositions",
      "maxTotalExposurePct",
      "maxConsecutiveLosses",
    ]);
    expect(NUMBER_FIELDS).toEqual([...COST_FIELDS, ...ACCOUNT_FIELDS, ...RISK_LIMIT_FIELDS]);
  });

  test("finds the rule of every field by its name", () => {
    for (const spec of NUMBER_FIELDS) {
      expect(NUMBER_FIELD_SPECS[spec.field]).toBe(spec);
    }
  });

  test("caps every cost at the backend's maximum", () => {
    expect(COST_FIELDS.map((spec) => spec.max)).toEqual(Array(COST_FIELDS.length).fill(MAX_COST_PCT));
  });

  test("lets only the risk limits other than the maximum leverage be left blank", () => {
    const optional = NUMBER_FIELDS.filter((spec) => spec.isOptional).map((spec) => spec.field);

    expect(optional).toEqual([
      "maxDailyLossPct",
      "maxDrawdownPct",
      "maxOpenPositions",
      "maxTotalExposurePct",
      "maxConsecutiveLosses",
    ]);
  });
});

describe("parseNumberField", () => {
  test("reads a blank optional field as no limit", () => {
    expect(parseNumberField("", MAX_DRAWDOWN)).toBeNull();
    expect(parseNumberField("   ", MAX_OPEN_POSITIONS)).toBeNull();
  });

  test("rejects a blank field that must have a value", () => {
    expect(parseNumberField("", TAKER)).toBeUndefined();
    expect(parseNumberField(" ", MAX_LEVERAGE)).toBeUndefined();
  });

  test("rejects text that is not a finite number", () => {
    expect(parseNumberField("abc", MAKER)).toBeUndefined();
    expect(parseNumberField("Infinity", MAX_LEVERAGE)).toBeUndefined();
    expect(parseNumberField("1,5", MAKER)).toBeUndefined();
  });

  test("rejects hexadecimal and exponent notation, which would otherwise be read as another amount", () => {
    expect(parseNumberField("0x5", MAX_LEVERAGE)).toBeUndefined();
    expect(parseNumberField("1e1", MAX_LEVERAGE)).toBeUndefined();
    expect(parseNumberField("0b11", MAX_LEVERAGE)).toBeUndefined();
  });

  test("accepts the lower bound only where the backend does", () => {
    expect(parseNumberField("0", MAKER)).toBe(0);
    expect(parseNumberField("0", TAKER)).toBeUndefined();
    expect(parseNumberField("0", MAX_OPEN_POSITIONS)).toBeUndefined();
    expect(parseNumberField("1", MAX_OPEN_POSITIONS)).toBe(1);
  });

  test("accepts the upper bound and rejects anything above it", () => {
    expect(parseNumberField("5", TAKER)).toBe(5);
    expect(parseNumberField("5.01", TAKER)).toBeUndefined();
    expect(parseNumberField("100", MAX_DRAWDOWN)).toBe(100);
    expect(parseNumberField("100.5", MAX_DRAWDOWN)).toBeUndefined();
    expect(parseNumberField("10001", MAX_OPEN_POSITIONS)).toBeUndefined();
  });

  test("puts no upper bound on the maximum leverage", () => {
    expect(parseNumberField("1000", MAX_LEVERAGE)).toBe(1000);
    expect(parseNumberField("-1", MAX_LEVERAGE)).toBeUndefined();
  });

  test("accepts only whole numbers for the count fields", () => {
    expect(parseNumberField("3", MAX_OPEN_POSITIONS)).toBe(3);
    expect(parseNumberField("2.5", MAX_OPEN_POSITIONS)).toBeUndefined();
  });

  test("ignores the spaces around a number", () => {
    expect(parseNumberField(" 0.05 ", TAKER)).toBe(0.05);
  });
});

describe("describeFieldRange", () => {
  test("describes a range that includes both ends", () => {
    expect(describeFieldRange(MAKER)).toBe("介於 0 到 5 之間的數值");
    expect(describeFieldRange(MAX_OPEN_POSITIONS)).toBe("介於 1 到 10,000 之間的整數");
  });

  test("describes a range that excludes the lower end", () => {
    expect(describeFieldRange(TAKER)).toBe("大於 0、不超過 5 的數值");
    expect(describeFieldRange(NUMBER_FIELD_SPECS.maxTotalExposurePct)).toBe(
      "大於 0、不超過 100,000 的數值",
    );
  });

  test("describes a range without an upper end", () => {
    expect(describeFieldRange(MAX_LEVERAGE)).toBe("大於 0 的數值");
  });
});

describe("describeNumberField", () => {
  test("says what the field does and what may be entered", () => {
    expect(describeNumberField(TAKER)).toBe(
      "吃單成交的手續費，占成交金額的百分比；必須大於 0。可填大於 0、不超過 5 的數值。",
    );
  });

  test("says that leaving an optional limit blank means no limit", () => {
    expect(describeNumberField(MAX_OPEN_POSITIONS)).toBe(
      "同時最多幾個部位；還沒成交的進場單也算。可填介於 1 到 10,000 之間的整數；留白表示不限制。",
    );
  });
});

describe("validateNumberField", () => {
  test("has nothing to say about a value inside the range", () => {
    expect(validateNumberField("0.05", TAKER)).toBeUndefined();
    expect(validateNumberField("", MAX_DRAWDOWN)).toBeUndefined();
  });

  test("explains that a backtest must include fees when the taker fee is zero", () => {
    expect(validateNumberField("0", TAKER)).toBe(
      "請輸入大於 0、不超過 5 的數值：回測必須包含手續費。",
    );
  });

  test("asks for a value inside the range when there is no further reason", () => {
    expect(validateNumberField("6", MAKER)).toBe("請輸入介於 0 到 5 之間的數值。");
    expect(validateNumberField("", MAX_LEVERAGE)).toBe("請輸入大於 0 的數值。");
  });

  test("reminds that an optional limit may be left blank", () => {
    expect(validateNumberField("0", MAX_DRAWDOWN)).toBe(
      "請輸入大於 0、不超過 100 的數值，或留白表示不限制。",
    );
    expect(validateNumberField("1.5", MAX_OPEN_POSITIONS)).toBe(
      "請輸入介於 1 到 10,000 之間的整數，或留白表示不限制。",
    );
  });
});
