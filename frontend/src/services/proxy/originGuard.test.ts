import { describe, expect, test } from "vitest";

import { isCrossSiteRequest } from "./originGuard";

describe("isCrossSiteRequest", () => {
  test("allows requests the browser marks as same-origin", () => {
    const headers = new Headers({ "Sec-Fetch-Site": "same-origin" });

    expect(isCrossSiteRequest(headers)).toBe(false);
  });

  test.each(["cross-site", "same-site", "none"])(
    "blocks requests the browser marks as %s",
    (fetchSite) => {
      const headers = new Headers({ "Sec-Fetch-Site": fetchSite });

      expect(isCrossSiteRequest(headers)).toBe(true);
    },
  );

  test("trusts Sec-Fetch-Site over a matching Origin header", () => {
    const headers = new Headers({
      "Sec-Fetch-Site": "cross-site",
      Origin: "http://localhost:3000",
      Host: "localhost:3000",
    });

    expect(isCrossSiteRequest(headers)).toBe(true);
  });

  test("allows an Origin that matches the Host when Sec-Fetch-Site is absent", () => {
    const headers = new Headers({ Origin: "http://192.168.1.10:3000", Host: "192.168.1.10:3000" });

    expect(isCrossSiteRequest(headers)).toBe(false);
  });

  test("blocks an Origin from another site", () => {
    const headers = new Headers({ Origin: "https://evil.example", Host: "localhost:3000" });

    expect(isCrossSiteRequest(headers)).toBe(true);
  });

  test("blocks an Origin on the same hostname but another port", () => {
    const headers = new Headers({ Origin: "http://localhost:4000", Host: "localhost:3000" });

    expect(isCrossSiteRequest(headers)).toBe(true);
  });

  test("blocks an opaque Origin", () => {
    const headers = new Headers({ Origin: "null", Host: "localhost:3000" });

    expect(isCrossSiteRequest(headers)).toBe(true);
  });

  test("blocks an Origin when the Host header is missing", () => {
    const headers = new Headers({ Origin: "http://localhost:3000" });

    expect(isCrossSiteRequest(headers)).toBe(true);
  });

  test("allows non-browser clients that send neither header", () => {
    expect(isCrossSiteRequest(new Headers())).toBe(false);
  });
});
