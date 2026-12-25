import { describe, expect, test } from "vitest";

import {
  ADMIN_API_KEY_HEADER,
  buildDownstreamHeaders,
  buildUpstreamHeaders,
  isSafeMethod,
} from "./headers";

const ADMIN_KEY = "server-side-admin-key";

function headerNames(headers: Headers): string[] {
  return [...headers.keys()].sort();
}

describe("isSafeMethod", () => {
  test.each(["GET", "HEAD", "get", "head"])("treats %s as read-only", (method) => {
    expect(isSafeMethod(method)).toBe(true);
  });

  test.each(["POST", "PUT", "PATCH", "DELETE", "post"])("treats %s as a write", (method) => {
    expect(isSafeMethod(method)).toBe(false);
  });
});

describe("buildUpstreamHeaders", () => {
  test("forwards only Accept and Content-Type from the browser request", () => {
    const incoming = new Headers({
      Accept: "application/json",
      "Content-Type": "application/json",
      Cookie: "session=abc",
      Host: "localhost:3000",
      Authorization: "Bearer browser-token",
      "User-Agent": "test-agent",
      "X-Forwarded-For": "10.0.0.1",
    });

    const headers = buildUpstreamHeaders("GET", incoming, ADMIN_KEY);

    expect(headerNames(headers)).toEqual(["accept", "content-type"]);
    expect(headers.get("accept")).toBe("application/json");
    expect(headers.get("content-type")).toBe("application/json");
  });

  test.each(["GET", "HEAD"])("does not attach the admin key to %s requests", (method) => {
    const headers = buildUpstreamHeaders(method, new Headers(), ADMIN_KEY);

    expect(headers.has(ADMIN_API_KEY_HEADER)).toBe(false);
  });

  test.each(["POST", "PUT", "PATCH", "DELETE"])(
    "attaches the server-side admin key to %s requests",
    (method) => {
      const headers = buildUpstreamHeaders(method, new Headers(), ADMIN_KEY);

      expect(headers.get(ADMIN_API_KEY_HEADER)).toBe(ADMIN_KEY);
    },
  );

  test("never forwards an X-API-Key supplied by the browser on a read request", () => {
    const incoming = new Headers({ "X-API-Key": "browser-supplied-key" });

    const headers = buildUpstreamHeaders("GET", incoming, ADMIN_KEY);

    expect(headers.has(ADMIN_API_KEY_HEADER)).toBe(false);
  });

  test("replaces an X-API-Key supplied by the browser on a write request", () => {
    const incoming = new Headers({ "X-API-Key": "browser-supplied-key" });

    const headers = buildUpstreamHeaders("POST", incoming, ADMIN_KEY);

    expect(headers.get(ADMIN_API_KEY_HEADER)).toBe(ADMIN_KEY);
  });

  test("sends no key at all when the admin key is not configured", () => {
    const incoming = new Headers({ "X-API-Key": "browser-supplied-key" });

    const headers = buildUpstreamHeaders("POST", incoming, null);

    expect(headers.has(ADMIN_API_KEY_HEADER)).toBe(false);
  });

  test("does not mutate the incoming headers", () => {
    const incoming = new Headers({ Accept: "application/json" });

    buildUpstreamHeaders("POST", incoming, ADMIN_KEY);

    expect(incoming.has(ADMIN_API_KEY_HEADER)).toBe(false);
  });
});

describe("buildDownstreamHeaders", () => {
  test("returns only allow-listed backend headers to the browser", () => {
    const upstream = new Headers({
      "Content-Type": "application/json",
      "Retry-After": "60",
      "Set-Cookie": "backend=1",
      "X-API-Key": ADMIN_KEY,
      Server: "uvicorn",
      "Content-Encoding": "gzip",
      "Content-Length": "123",
    });

    const headers = buildDownstreamHeaders(upstream);

    expect(headerNames(headers)).toEqual(["cache-control", "content-type", "retry-after"]);
    expect(headers.get("retry-after")).toBe("60");
  });

  test("defaults to no-store when the backend sets no Cache-Control", () => {
    const headers = buildDownstreamHeaders(new Headers());

    expect(headers.get("cache-control")).toBe("no-store");
  });

  test("keeps the Cache-Control chosen by the backend", () => {
    const headers = buildDownstreamHeaders(new Headers({ "Cache-Control": "max-age=30" }));

    expect(headers.get("cache-control")).toBe("max-age=30");
  });
});
