import { describe, expect, test } from "vitest";

import { SYNC_DATA_TYPES } from "@/types/market";

import { CAPABILITY_LABELS, labelFor, SYNC_DATA_TYPE_LABELS, SYNC_MODE_LABELS } from "./labels";

describe("labelFor", () => {
  test("translates a code the frontend knows", () => {
    expect(labelFor(SYNC_MODE_LABELS, "incremental")).toBe("增量");
    expect(labelFor(CAPABILITY_LABELS, "liquidations")).toBe("強制平倉");
  });

  test("shows the code itself when the backend adds one later", () => {
    expect(labelFor(SYNC_MODE_LABELS, "replay")).toBe("replay");
  });

  test("has a name for every data type the sync form offers", () => {
    const labels = SYNC_DATA_TYPES.map((dataType) => labelFor(SYNC_DATA_TYPE_LABELS, dataType));

    expect(labels).toEqual(["K 線", "合約規格", "資金費率", "未平倉量", "委託簿"]);
  });
});
