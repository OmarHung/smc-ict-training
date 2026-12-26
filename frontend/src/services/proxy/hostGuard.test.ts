import { describe, expect, test } from "vitest";

import { isAllowedHost, readHostname } from "./hostGuard";

const LOCAL_HOSTS = ["localhost", "127.0.0.1"];

describe("readHostname", () => {
  test.each([
    ["localhost:3000", "localhost"],
    ["LocalHost", "localhost"],
    [" 127.0.0.1:3000 ", "127.0.0.1"],
    ["[::1]:3000", "[::1]"],
    ["[::1]", "[::1]"],
  ])("reads %s as %s", (value, expected) => {
    expect(readHostname(value)).toBe(expected);
  });

  test.each([
    "localhost:3000@evil.example",
    "localhost:evil.example",
    "localhost:3000, evil.example",
    "localhost:",
    "localhost:123456",
    "local host",
    "localhost/path",
    "[::1]x:3000",
    "[::1",
    "",
  ])("does not read a host name out of the malformed value %s", (value) => {
    expect(readHostname(value)).toBeNull();
  });
});

describe("isAllowedHost", () => {
  test("allows a listed host on any port", () => {
    const headers = new Headers({ Host: "localhost:3000" });

    expect(isAllowedHost(headers, LOCAL_HOSTS)).toBe(true);
  });

  test("ignores the letter case of the Host header", () => {
    const headers = new Headers({ Host: "LOCALHOST:3000" });

    expect(isAllowedHost(headers, LOCAL_HOSTS)).toBe(true);
  });

  test("rejects a host that is not listed, such as a domain rebound to this machine", () => {
    const headers = new Headers({ Host: "evil.example:3000" });

    expect(isAllowedHost(headers, LOCAL_HOSTS)).toBe(false);
  });

  test("rejects a host that only starts with a listed name", () => {
    const headers = new Headers({ Host: "localhost.evil.example" });

    expect(isAllowedHost(headers, LOCAL_HOSTS)).toBe(false);
  });

  test.each([
    "localhost:3000@evil.example",
    "localhost:evil.example",
    "localhost:3000, evil.example",
  ])("rejects the malformed host %s although it starts with a listed name", (host) => {
    expect(isAllowedHost(new Headers({ Host: host }), LOCAL_HOSTS)).toBe(false);
  });

  test("rejects a request without a Host header", () => {
    expect(isAllowedHost(new Headers(), LOCAL_HOSTS)).toBe(false);
  });

  test("allows every host when the list contains the wildcard", () => {
    const headers = new Headers({ Host: "anything.example" });

    expect(isAllowedHost(headers, ["*"])).toBe(true);
  });

  test("allows nothing when the list is empty", () => {
    const headers = new Headers({ Host: "localhost:3000" });

    expect(isAllowedHost(headers, [])).toBe(false);
  });
});
