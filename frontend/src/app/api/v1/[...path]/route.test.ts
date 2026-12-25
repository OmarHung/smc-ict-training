import { afterEach, describe, expect, test, vi } from "vitest";

import { DELETE, GET, PATCH, POST, PUT } from "./route";

const ORIGIN = "http://localhost:3000";
const ADMIN_KEY = "server-side-admin-key";

type UpstreamCall = [url: URL, init: RequestInit];

/** 把全域 fetch 換成固定回應的替身，並回傳它收到的呼叫。 */
function stubUpstream(response: () => Response): UpstreamCall[] {
  const calls: UpstreamCall[] = [];
  vi.stubGlobal("fetch", async (url: URL, init: RequestInit) => {
    calls.push([url, init]);
    return response();
  });
  return calls;
}

function okEnvelope(): Response {
  return Response.json({ success: true, data: { status: "ok" }, error: null, meta: null });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("/api/v1/[...path] route", () => {
  test("answers 502 with the error envelope when the backend is not running", async () => {
    const refused = new TypeError("fetch failed", { cause: { code: "ECONNREFUSED" } });
    vi.stubGlobal("fetch", async () => {
      throw refused;
    });

    const response = await GET(new Request(`${ORIGIN}/api/v1/health`));

    expect(response.status).toBe(502);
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

  test("forwards to localhost:8000 when BACKEND_INTERNAL_URL is not set", async () => {
    vi.stubEnv("BACKEND_INTERNAL_URL", "");
    const calls = stubUpstream(okEnvelope);

    await GET(new Request(`${ORIGIN}/api/v1/system/info`));

    expect(calls[0][0].toString()).toBe("http://localhost:8000/api/v1/system/info");
  });

  test("forwards to BACKEND_INTERNAL_URL, read at request time", async () => {
    vi.stubEnv("BACKEND_INTERNAL_URL", "http://backend:8000");
    const calls = stubUpstream(okEnvelope);

    const response = await GET(new Request(`${ORIGIN}/api/v1/health`));

    expect(calls[0][0].toString()).toBe("http://backend:8000/api/v1/health");
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ success: true, data: { status: "ok" } });
  });

  test("does not add the admin key to a GET", async () => {
    vi.stubEnv("ADMIN_API_KEY", ADMIN_KEY);
    const calls = stubUpstream(okEnvelope);

    await GET(new Request(`${ORIGIN}/api/v1/health`, { headers: { "X-API-Key": "from-browser" } }));

    expect(new Headers(calls[0][1].headers).has("x-api-key")).toBe(false);
  });

  test.each([
    ["POST", POST],
    ["PUT", PUT],
    ["PATCH", PATCH],
    ["DELETE", DELETE],
  ] as const)("adds the server-side admin key to a %s", async (method, handler) => {
    vi.stubEnv("ADMIN_API_KEY", ADMIN_KEY);
    const calls = stubUpstream(okEnvelope);
    const request = new Request(`${ORIGIN}/api/v1/jobs/1`, {
      method,
      headers: { "X-API-Key": "from-browser", Cookie: "session=abc" },
    });

    await handler(request);

    const sent = new Headers(calls[0][1].headers);
    expect(calls[0][1].method).toBe(method);
    expect(sent.get("x-api-key")).toBe(ADMIN_KEY);
    expect(sent.has("cookie")).toBe(false);
  });

  test("never returns the admin key to the browser", async () => {
    vi.stubEnv("ADMIN_API_KEY", ADMIN_KEY);
    stubUpstream(() =>
      Response.json(
        { success: true, data: null, error: null, meta: null },
        { headers: { "X-API-Key": ADMIN_KEY, "Set-Cookie": "session=abc" } },
      ),
    );

    const response = await POST(new Request(`${ORIGIN}/api/v1/jobs`, { method: "POST" }));

    expect([...response.headers.keys()].sort()).toEqual(["cache-control", "content-type"]);
    expect(await response.text()).not.toContain(ADMIN_KEY);
  });
});
