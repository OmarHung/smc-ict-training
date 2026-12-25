import { describe, expect, test } from "vitest";

import { DEFAULT_BACKEND_INTERNAL_URL, readProxyConfig } from "./config";

describe("readProxyConfig", () => {
  test("falls back to the local backend and no admin key when nothing is set", () => {
    const config = readProxyConfig({});

    expect(config).toEqual({
      backendBaseUrl: DEFAULT_BACKEND_INTERNAL_URL,
      adminApiKey: null,
    });
  });

  test("reads the backend url and admin key from the environment", () => {
    const config = readProxyConfig({
      BACKEND_INTERNAL_URL: "http://backend:8000",
      ADMIN_API_KEY: "secret-key",
    });

    expect(config).toEqual({
      backendBaseUrl: "http://backend:8000",
      adminApiKey: "secret-key",
    });
  });

  test("treats blank values as unset", () => {
    const config = readProxyConfig({ BACKEND_INTERNAL_URL: "  ", ADMIN_API_KEY: "" });

    expect(config.backendBaseUrl).toBe(DEFAULT_BACKEND_INTERNAL_URL);
    expect(config.adminApiKey).toBeNull();
  });
});
