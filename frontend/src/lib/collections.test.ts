import { describe, expect, test } from "vitest";

import { prependById, replaceById, toggleItem, toggleMember } from "./collections";

describe("toggleItem", () => {
  test("adds an item that is not selected", () => {
    expect(toggleItem(["1H"], "4H")).toEqual(["1H", "4H"]);
  });

  test("removes an item that is selected", () => {
    expect(toggleItem(["1H", "4H"], "1H")).toEqual(["4H"]);
  });

  test("leaves the current selection untouched", () => {
    const selected = ["1H"];

    toggleItem(selected, "4H");

    expect(selected).toEqual(["1H"]);
  });
});

describe("toggleMember", () => {
  test("adds a member that is not in the set", () => {
    expect(toggleMember(new Set([1]), 2)).toEqual(new Set([1, 2]));
  });

  test("removes a member that is in the set", () => {
    expect(toggleMember(new Set(["a", "b"]), "b")).toEqual(new Set(["a"]));
  });

  test("returns a new set and leaves the current one untouched", () => {
    const current = new Set([1]);

    const next = toggleMember(current, 2);

    expect(next).not.toBe(current);
    expect(current).toEqual(new Set([1]));
  });
});

describe("prependById", () => {
  const FIRST = { id: "a", status: "running" };
  const SECOND = { id: "b", status: "succeeded" };

  test("puts the new records in front of the ones already listed", () => {
    expect(prependById([SECOND], [FIRST])).toEqual([FIRST, SECOND]);
  });

  test("replaces a listed record with the newer copy instead of listing it twice", () => {
    const finished = { ...FIRST, status: "succeeded" };

    expect(prependById([FIRST, SECOND], [finished])).toEqual([finished, SECOND]);
  });

  test("starts the list when it has not loaded yet", () => {
    expect(prependById(undefined, [FIRST])).toEqual([FIRST]);
  });
});

describe("replaceById", () => {
  const first = { id: "a", status: "failed" };
  const second = { id: "b", status: "succeeded" };

  test("swaps in the new content of the record with the same id, keeping the order", () => {
    const current = [first, second];
    const updated = { id: "a", status: "pending" };

    const next = replaceById(current, updated);

    expect(next).toEqual([updated, second]);
    expect(current).toEqual([first, second]);
  });

  test("leaves the list as it is when the record is not in it", () => {
    expect(replaceById([first], { id: "z", status: "pending" })).toEqual([first]);
  });

  test("stays without a list while none has been loaded", () => {
    expect(replaceById(undefined, first)).toBeUndefined();
  });
});
