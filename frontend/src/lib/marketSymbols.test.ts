import { describe, expect, test } from "vitest";

import { describeSymbol, listExchanges, symbolKey } from "./marketSymbols";

const OKX_BTC = { exchange: "okx", symbol: "BTC-USDT-SWAP" };
const OKX_ETH = { exchange: "okx", symbol: "ETH-USDT-SWAP" };
const BINANCE_BTC = { exchange: "binance", symbol: "BTC-USDT-SWAP" };

describe("symbolKey", () => {
  test("tells the same code on two exchanges apart", () => {
    expect(symbolKey(OKX_BTC)).toBe("okx:BTC-USDT-SWAP");
    expect(symbolKey(OKX_BTC)).not.toBe(symbolKey(BINANCE_BTC));
  });
});

describe("listExchanges", () => {
  test("lists each exchange once, in order of appearance", () => {
    expect(listExchanges([OKX_BTC, BINANCE_BTC, OKX_ETH])).toEqual(["okx", "binance"]);
  });

  test("is empty when there are no symbols", () => {
    expect(listExchanges([])).toEqual([]);
  });
});

describe("describeSymbol", () => {
  test("shows only the code when one exchange is in use", () => {
    expect(describeSymbol(OKX_BTC, false)).toBe("BTC-USDT-SWAP");
  });

  test("adds the exchange when it is needed to tell symbols apart", () => {
    expect(describeSymbol(BINANCE_BTC, true)).toBe("BTC-USDT-SWAP · binance");
  });
});
