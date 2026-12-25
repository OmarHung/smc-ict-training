import { describe, expect, test } from "vitest";
import { z } from "zod";

import { apiRequest, apiRequestWithMeta } from "./apiClient";
import { ApiError } from "./apiError";

const itemSchema = z.object({ id: z.number(), name: z.string() });
const ITEM = { id: 1, name: "demo" };

interface CapturedCall {
  path: string;
  init: RequestInit;
}

function envelope(data: unknown): Record<string, unknown> {
  return { success: true, data, error: null, meta: null };
}

function failure(code: string, message: string, details?: unknown): Record<string, unknown> {
  return { success: false, data: null, error: { code, message, details }, meta: null };
}

/** 建立一個假的 fetch，回傳固定的回應並記錄呼叫內容。 */
function stubFetch(response: Response) {
  const calls: CapturedCall[] = [];
  const fetchImpl = async (path: string, init: RequestInit) => {
    calls.push({ path, init });
    return response;
  };
  return { fetchImpl, calls };
}

/** 執行會失敗的請求並取回 ApiError，沒有失敗或型別不對就讓測試失敗。 */
async function captureApiError(run: () => Promise<unknown>): Promise<ApiError> {
  try {
    await run();
  } catch (error) {
    if (error instanceof ApiError) {
      return error;
    }
    throw error;
  }
  throw new Error("expected the request to fail");
}

describe("apiRequest: envelope parsing", () => {
  test("returns the validated data of a successful envelope", async () => {
    const { fetchImpl } = stubFetch(Response.json(envelope(ITEM)));

    const data = await apiRequest("/api/v1/items/1", itemSchema, { fetchImpl });

    expect(data).toEqual(ITEM);
  });

  test("returns data from a successful envelope even when the http status is 503", async () => {
    const { fetchImpl } = stubFetch(Response.json(envelope(ITEM), { status: 503 }));

    const data = await apiRequest("/api/v1/health", itemSchema, { fetchImpl });

    expect(data).toEqual(ITEM);
  });

  test("drops fields the schema does not know about", async () => {
    const { fetchImpl } = stubFetch(Response.json(envelope({ ...ITEM, added_later: true })));

    const data = await apiRequest("/api/v1/items/1", itemSchema, { fetchImpl });

    expect(data).toEqual(ITEM);
  });

  test("sends a GET with an Accept header and no body by default", async () => {
    const { fetchImpl, calls } = stubFetch(Response.json(envelope(ITEM)));

    await apiRequest("/api/v1/items/1", itemSchema, { fetchImpl });

    expect(calls[0].path).toBe("/api/v1/items/1");
    expect(calls[0].init.method).toBe("GET");
    expect(calls[0].init.body).toBeUndefined();
    expect(calls[0].init.cache).toBe("no-store");
    expect(calls[0].init.headers).toEqual({ Accept: "application/json" });
  });

  test("serialises the body as json for write requests", async () => {
    const { fetchImpl, calls } = stubFetch(Response.json(envelope(ITEM), { status: 201 }));

    await apiRequest("/api/v1/items", itemSchema, {
      method: "POST",
      body: { name: "demo" },
      fetchImpl,
    });

    expect(calls[0].init.method).toBe("POST");
    expect(calls[0].init.body).toBe('{"name":"demo"}');
    expect(calls[0].init.headers).toEqual({
      Accept: "application/json",
      "Content-Type": "application/json",
    });
  });

  test("passes the abort signal through to fetch", async () => {
    const { fetchImpl, calls } = stubFetch(Response.json(envelope(ITEM)));
    const controller = new AbortController();

    await apiRequest("/api/v1/items/1", itemSchema, { fetchImpl, signal: controller.signal });

    expect(calls[0].init.signal).toBe(controller.signal);
  });
});

describe("apiRequest: error handling", () => {
  test("throws the code, message, details and status of a failed envelope", async () => {
    const body = failure("BACKEND_UNREACHABLE", "無法連線到後端", { cause: "ECONNREFUSED" });
    const { fetchImpl } = stubFetch(Response.json(body, { status: 502 }));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/health", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("BACKEND_UNREACHABLE");
    expect(error.message).toBe("無法連線到後端");
    expect(error.status).toBe(502);
    expect(error.details).toEqual({ cause: "ECONNREFUSED" });
  });

  test("treats success:false as a failure even when the http status is 200", async () => {
    const { fetchImpl } = stubFetch(Response.json(failure("NOT_FOUND", "找不到資料")));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/items/9", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("NOT_FOUND");
    expect(error.status).toBe(200);
  });

  test("falls back to UNKNOWN_ERROR when a failed envelope carries no error body", async () => {
    const body = { success: false, data: null, error: null, meta: null };
    const { fetchImpl } = stubFetch(Response.json(body, { status: 500 }));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/items/1", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("UNKNOWN_ERROR");
    expect(error.status).toBe(500);
  });

  test("reports NETWORK_ERROR when the request never reaches the server", async () => {
    const cause = new TypeError("Failed to fetch");
    const fetchImpl = async () => {
      throw cause;
    };

    const error = await captureApiError(() =>
      apiRequest("/api/v1/health", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("NETWORK_ERROR");
    expect(error.status).toBe(0);
    expect(error.cause).toBe(cause);
  });

  test("rethrows the original error when the caller aborted the request", async () => {
    const controller = new AbortController();
    controller.abort();
    const abortError = new DOMException("Aborted", "AbortError");
    const fetchImpl = async () => {
      throw abortError;
    };

    const request = apiRequest("/api/v1/health", itemSchema, {
      fetchImpl,
      signal: controller.signal,
    });

    await expect(request).rejects.toBe(abortError);
  });

  test("reports INVALID_RESPONSE when the body is not json", async () => {
    const { fetchImpl } = stubFetch(new Response("<html>Bad Gateway</html>", { status: 502 }));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/health", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("INVALID_RESPONSE");
    expect(error.status).toBe(502);
  });

  test.each([
    ["a bare object", { detail: "Not Found" }],
    ["an array", [1, 2, 3]],
    ["null", null],
    ["an envelope without meta", { success: true, data: ITEM, error: null }],
    ["an envelope with a malformed error", { success: false, data: null, error: "x", meta: null }],
  ])("reports INVALID_RESPONSE when the body is %s", async (_label, body) => {
    const { fetchImpl } = stubFetch(Response.json(body, { status: 404 }));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/health", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("INVALID_RESPONSE");
    expect(error.status).toBe(404);
  });

  test("reports INVALID_RESPONSE with the schema issues when data breaks the contract", async () => {
    const { fetchImpl } = stubFetch(Response.json(envelope({ id: "1", name: "demo" })));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/items/1", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("INVALID_RESPONSE");
    expect(error.details).toEqual([expect.objectContaining({ path: ["id"] })]);
  });

  test("reports INVALID_RESPONSE when a successful envelope has no data", async () => {
    const { fetchImpl } = stubFetch(Response.json(envelope(null)));

    const error = await captureApiError(() =>
      apiRequest("/api/v1/items/1", itemSchema, { fetchImpl }),
    );

    expect(error.code).toBe("INVALID_RESPONSE");
  });

  test.each(["http://localhost:8000/api/v1/health", "/health", "api/v1/health"])(
    "refuses the path %s that would bypass the proxy",
    async (path) => {
      const { fetchImpl, calls } = stubFetch(Response.json(envelope(ITEM)));

      await expect(apiRequest(path, itemSchema, { fetchImpl })).rejects.toThrow(/API 路徑/);
      expect(calls).toHaveLength(0);
    },
  );
});

describe("apiRequestWithMeta", () => {
  const metaSchema = z.object({ run_id: z.string() });
  const META = { run_id: "run-1" };

  function envelopeWithMeta(data: unknown, meta: unknown): Record<string, unknown> {
    return { success: true, data, error: null, meta };
  }

  test("returns the validated data together with the validated meta", async () => {
    const body = envelopeWithMeta(ITEM, { ...META, added_later: true });
    const { fetchImpl } = stubFetch(Response.json(body));

    const result = await apiRequestWithMeta("/api/v1/items/1", itemSchema, metaSchema, {
      fetchImpl,
    });

    expect(result).toEqual({ data: ITEM, meta: META });
  });

  test.each([
    ["missing", null],
    ["of another shape", { run_id: 7 }],
  ])("reports INVALID_RESPONSE when the meta is %s", async (_label, meta) => {
    const { fetchImpl } = stubFetch(Response.json(envelopeWithMeta(ITEM, meta)));

    const error = await captureApiError(() =>
      apiRequestWithMeta("/api/v1/items/1", itemSchema, metaSchema, { fetchImpl }),
    );

    expect(error.code).toBe("INVALID_RESPONSE");
    expect(error.status).toBe(200);
  });

  test("reports INVALID_RESPONSE when the data breaks the contract", async () => {
    const { fetchImpl } = stubFetch(Response.json(envelopeWithMeta({ id: "1" }, META)));

    const error = await captureApiError(() =>
      apiRequestWithMeta("/api/v1/items/1", itemSchema, metaSchema, { fetchImpl }),
    );

    expect(error.code).toBe("INVALID_RESPONSE");
  });

  test("throws the error of a failed envelope without looking at the meta", async () => {
    const body = failure("NOT_FOUND", "尚未有完成的分析");
    const { fetchImpl } = stubFetch(Response.json(body, { status: 404 }));

    const error = await captureApiError(() =>
      apiRequestWithMeta("/api/v1/items/1", itemSchema, metaSchema, { fetchImpl }),
    );

    expect(error).toMatchObject({ code: "NOT_FOUND", message: "尚未有完成的分析", status: 404 });
  });

  test("refuses a path that would bypass the proxy", async () => {
    const { fetchImpl, calls } = stubFetch(Response.json(envelopeWithMeta(ITEM, META)));

    await expect(
      apiRequestWithMeta("/health", itemSchema, metaSchema, { fetchImpl }),
    ).rejects.toThrow(/API 路徑/);
    expect(calls).toHaveLength(0);
  });
});
