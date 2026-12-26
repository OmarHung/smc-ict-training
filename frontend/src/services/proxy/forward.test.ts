import { describe, expect, test, vi } from "vitest";

import { UPSTREAM_TIMEOUT_MS, type ProxyConfig } from "./config";
import { forwardToBackend, type FetchLike } from "./forward";

const ADMIN_KEY = "server-side-admin-key";
const CONFIG: ProxyConfig = { backendBaseUrl: "http://backend:8000", adminApiKey: ADMIN_KEY };
const ORIGIN = "http://localhost:3000";

interface CapturedCall {
  url: URL;
  init: RequestInit;
}

/** 建立一個假的 fetch，回傳固定的回應並記錄呼叫內容。 */
function stubFetch(response: Response): { fetchImpl: FetchLike; calls: CapturedCall[] } {
  const calls: CapturedCall[] = [];
  const fetchImpl: FetchLike = async (url, init) => {
    calls.push({ url, init });
    return response;
  };
  return { fetchImpl, calls };
}

function failingFetch(error: unknown): FetchLike {
  return async () => {
    throw error;
  };
}

function sentHeaders(call: CapturedCall): Headers {
  return new Headers(call.init.headers);
}

describe("forwardToBackend", () => {
  test("forwards a GET with its query string and returns the backend response", async () => {
    const backendBody = { success: true, data: { status: "ok" }, error: null, meta: null };
    const { fetchImpl, calls } = stubFetch(Response.json(backendBody));
    const request = new Request(`${ORIGIN}/api/v1/health?verbose=1`, {
      headers: { Accept: "application/json", Cookie: "session=abc", "X-API-Key": "from-browser" },
    });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(calls).toHaveLength(1);
    expect(calls[0].url.toString()).toBe("http://backend:8000/api/v1/health?verbose=1");
    expect(calls[0].init.method).toBe("GET");
    expect(calls[0].init.body).toBeUndefined();
    expect(calls[0].init.redirect).toBe("manual");
    expect([...sentHeaders(calls[0]).keys()]).toEqual(["accept"]);
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(backendBody);
  });

  test("keeps the backend status code, such as 503 for a down health report", async () => {
    const backendBody = { success: true, data: { status: "down" }, error: null, meta: null };
    const { fetchImpl } = stubFetch(Response.json(backendBody, { status: 503 }));

    const response = await forwardToBackend(
      new Request(`${ORIGIN}/api/v1/health`),
      CONFIG,
      fetchImpl,
    );

    expect(response.status).toBe(503);
    expect(await response.json()).toEqual(backendBody);
  });

  test("forwards the body of a write request and attaches the admin key", async () => {
    const { fetchImpl, calls } = stubFetch(Response.json({ success: true }, { status: 201 }));
    const request = new Request(`${ORIGIN}/api/v1/datasets`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin" },
      body: JSON.stringify({ name: "demo" }),
    });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    const sentBody = new TextDecoder().decode(calls[0].init.body as ArrayBuffer);
    expect(sentBody).toBe('{"name":"demo"}');
    expect(sentHeaders(calls[0]).get("x-api-key")).toBe(ADMIN_KEY);
    expect(sentHeaders(calls[0]).get("content-type")).toBe("application/json");
    expect(response.status).toBe(201);
  });

  test("sends no body for a write request without one", async () => {
    const { fetchImpl, calls } = stubFetch(new Response(null, { status: 204 }));
    const request = new Request(`${ORIGIN}/api/v1/datasets/1`, { method: "DELETE" });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(calls[0].init.body).toBeUndefined();
    expect(response.status).toBe(204);
    expect(response.body).toBeNull();
  });

  test("never returns the admin key or backend-only headers to the browser", async () => {
    const upstream = Response.json(
      { success: true },
      { headers: { "X-API-Key": ADMIN_KEY, "Set-Cookie": "backend=1", Server: "uvicorn" } },
    );
    const { fetchImpl } = stubFetch(upstream);
    const request = new Request(`${ORIGIN}/api/v1/datasets`, { method: "POST" });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(response.headers.has("x-api-key")).toBe(false);
    expect(response.headers.has("set-cookie")).toBe(false);
    expect(response.headers.has("server")).toBe(false);
  });

  test("blocks a cross-site write before contacting the backend", async () => {
    const fetchImpl = vi.fn<FetchLike>();
    const request = new Request(`${ORIGIN}/api/v1/datasets`, {
      method: "POST",
      headers: { Origin: "https://evil.example", Host: "localhost:3000" },
    });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(fetchImpl).not.toHaveBeenCalled();
    expect(response.status).toBe(403);
    expect((await response.json()).error.code).toBe("CROSS_SITE_REQUEST_BLOCKED");
  });

  test("does not apply the cross-site check to read requests", async () => {
    const { fetchImpl, calls } = stubFetch(Response.json({ success: true }));
    const request = new Request(`${ORIGIN}/api/v1/health`, {
      headers: { "Sec-Fetch-Site": "cross-site" },
    });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(calls).toHaveLength(1);
    expect(response.status).toBe(200);
  });

  test("rejects a path that escapes the api prefix without contacting the backend", async () => {
    const fetchImpl = vi.fn<FetchLike>();
    const request = new Request(`${ORIGIN}/api/v1/%2e%2e/metrics`);

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(fetchImpl).not.toHaveBeenCalled();
    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe("INVALID_PATH");
  });

  test("reports a misconfigured backend url without leaking its value", async () => {
    const fetchImpl = vi.fn<FetchLike>();
    const config: ProxyConfig = { backendBaseUrl: "ftp://internal-host", adminApiKey: null };

    const response = await forwardToBackend(
      new Request(`${ORIGIN}/api/v1/health`),
      config,
      fetchImpl,
    );
    const text = await response.text();

    expect(response.status).toBe(500);
    expect(JSON.parse(text).error.code).toBe("PROXY_MISCONFIGURED");
    expect(text).not.toContain("internal-host");
  });

  test("returns a 502 envelope when the backend cannot be reached", async () => {
    const networkError = new TypeError("fetch failed", { cause: { code: "ECONNREFUSED" } });

    const response = await forwardToBackend(
      new Request(`${ORIGIN}/api/v1/health`),
      CONFIG,
      failingFetch(networkError),
    );

    expect(response.status).toBe(502);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(await response.json()).toEqual({
      success: false,
      data: null,
      error: {
        code: "BACKEND_UNREACHABLE",
        message: "無法連線到後端 API 服務，請確認後端是否已啟動。",
        details: { cause: "ECONNREFUSED" },
      },
      meta: null,
    });
  });

  test("omits details when the network error has no cause code", async () => {
    const response = await forwardToBackend(
      new Request(`${ORIGIN}/api/v1/health`),
      CONFIG,
      failingFetch(new TypeError("fetch failed")),
    );

    const body = await response.json();
    expect(body.error.code).toBe("BACKEND_UNREACHABLE");
    expect("details" in body.error).toBe(false);
  });

  test("returns a 504 envelope when the backend times out", async () => {
    const timeoutError = new DOMException("The operation timed out", "TimeoutError");

    const response = await forwardToBackend(
      new Request(`${ORIGIN}/api/v1/health`),
      CONFIG,
      failingFetch(timeoutError),
    );

    expect(response.status).toBe(504);
    expect((await response.json()).error.code).toBe("BACKEND_TIMEOUT");
  });

  test("returns a 504 envelope when the backend sends no response within the time limit", async () => {
    vi.useFakeTimers();
    try {
      // 後端完全沒有回應：只有在請求被中止時才結束
      const silentBackend: FetchLike = (_url, init) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        });

      const pending = forwardToBackend(new Request(`${ORIGIN}/api/v1/health`), CONFIG, silentBackend);
      await vi.advanceTimersByTimeAsync(UPSTREAM_TIMEOUT_MS);
      const response = await pending;

      expect(response.status).toBe(504);
      expect((await response.json()).error.code).toBe("BACKEND_TIMEOUT");
    } finally {
      vi.useRealTimers();
    }
  });

  test("does not cut off a download that is still arriving after the time limit", async () => {
    vi.useFakeTimers();
    try {
      // 標頭馬上回來，內容（例如匯出的檔案）過了很久才送完
      const { fetchImpl, calls } = stubFetch(
        new Response("setup_id\nabc\n", {
          headers: { "Content-Disposition": 'attachment; filename="set-v1.csv"' },
        }),
      );

      const response = await forwardToBackend(
        new Request(`${ORIGIN}/api/v1/datasets/abc/export`),
        CONFIG,
        fetchImpl,
      );
      await vi.advanceTimersByTimeAsync(UPSTREAM_TIMEOUT_MS * 3);

      expect(calls[0]?.init.signal?.aborted).toBe(false);
      expect(await response.text()).toBe("setup_id\nabc\n");
    } finally {
      vi.useRealTimers();
    }
  });

  test("stops waiting for the time limit once the backend has failed", async () => {
    vi.useFakeTimers();
    try {
      await forwardToBackend(
        new Request(`${ORIGIN}/api/v1/health`),
        CONFIG,
        failingFetch(new TypeError("fetch failed")),
      );

      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  test("refuses to follow or relay a backend redirect", async () => {
    const redirect = new Response(null, {
      status: 307,
      headers: { Location: "http://other-host/api/v1/datasets/" },
    });
    const { fetchImpl } = stubFetch(redirect);
    const request = new Request(`${ORIGIN}/api/v1/datasets`, { method: "POST" });

    const response = await forwardToBackend(request, CONFIG, fetchImpl);

    expect(response.status).toBe(502);
    expect(response.headers.has("location")).toBe(false);
    expect((await response.json()).error.code).toBe("BACKEND_REDIRECT_BLOCKED");
  });
});
