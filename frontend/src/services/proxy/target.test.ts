import { describe, expect, test } from "vitest";

import { buildUpstreamUrl } from "./target";

const BACKEND = "http://backend:8000";

function expectUrl(pathname: string, search = "", base = BACKEND): string {
  const target = buildUpstreamUrl(base, pathname, search);
  if (!target.ok) {
    throw new Error(`expected a valid target, got ${target.code}`);
  }
  return target.url.toString();
}

describe("buildUpstreamUrl", () => {
  test("maps an api path onto the backend origin", () => {
    expect(expectUrl("/api/v1/health")).toBe("http://backend:8000/api/v1/health");
  });

  test("keeps nested paths and the query string", () => {
    expect(expectUrl("/api/v1/system/info", "?verbose=1&tag=a%20b")).toBe(
      "http://backend:8000/api/v1/system/info?verbose=1&tag=a%20b",
    );
  });

  test("keeps percent-encoded characters inside a segment", () => {
    expect(expectUrl("/api/v1/symbols/BTC%20USDT")).toBe(
      "http://backend:8000/api/v1/symbols/BTC%20USDT",
    );
  });

  test("supports a backend url with a trailing slash or a base path", () => {
    expect(expectUrl("/api/v1/health", "", "http://backend:8000/")).toBe(
      "http://backend:8000/api/v1/health",
    );
    expect(expectUrl("/api/v1/health", "", "https://example.test/platform/")).toBe(
      "https://example.test/platform/api/v1/health",
    );
  });

  test.each([
    "/api/v1/../admin",
    "/api/v1/%2e%2e/admin",
    "/api/v1/%2E%2E/admin",
    "/api/v1/./health",
    "/api/v1/a%2Fb",
    "/api/v1/a%5Cb",
    "/api/v1//health",
    "/api/v1/health/",
    "/api/v1/",
    "/api/v1/a%00b",
    "/api/v1/%E0%A4%A",
  ])("rejects the unsafe path %s", (pathname) => {
    expect(buildUpstreamUrl(BACKEND, pathname, "")).toEqual({ ok: false, code: "INVALID_PATH" });
  });

  test.each(["/health", "/metrics", "/api/v2/health", "/api/v1", ""])(
    "rejects the path %s outside the api prefix",
    (pathname) => {
      expect(buildUpstreamUrl(BACKEND, pathname, "")).toEqual({ ok: false, code: "INVALID_PATH" });
    },
  );

  test.each(["", "not a url", "ftp://backend:8000", "file:///etc/passwd"])(
    "rejects the invalid backend url %j",
    (backendBaseUrl) => {
      expect(buildUpstreamUrl(backendBaseUrl, "/api/v1/health", "")).toEqual({
        ok: false,
        code: "INVALID_BACKEND_URL",
      });
    },
  );
});
