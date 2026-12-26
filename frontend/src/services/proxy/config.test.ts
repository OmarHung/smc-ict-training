import { describe, expect, test } from "vitest";

import { DEFAULT_ALLOWED_HOSTS, DEFAULT_BACKEND_INTERNAL_URL, readProxyConfig } from "./config";

describe("readProxyConfig", () => {
  test("falls back to the local backend and no admin key when nothing is set", () => {
    const config = readProxyConfig({});

    expect(config).toEqual({
      backendBaseUrl: DEFAULT_BACKEND_INTERNAL_URL,
      adminApiKey: null,
      allowedHosts: DEFAULT_ALLOWED_HOSTS,
    });
    expect(DEFAULT_ALLOWED_HOSTS).toEqual(["localhost", "127.0.0.1"]);
  });

  test("reads the backend url and admin key from the environment", () => {
    const config = readProxyConfig({
      BACKEND_INTERNAL_URL: "http://backend:8000",
      ADMIN_API_KEY: "secret-key",
    });

    expect(config).toEqual({
      backendBaseUrl: "http://backend:8000",
      adminApiKey: "secret-key",
      allowedHosts: DEFAULT_ALLOWED_HOSTS,
    });
  });

  test("treats blank values as unset", () => {
    const config = readProxyConfig({ BACKEND_INTERNAL_URL: "  ", ADMIN_API_KEY: "" });

    expect(config.backendBaseUrl).toBe(DEFAULT_BACKEND_INTERNAL_URL);
    expect(config.adminApiKey).toBeNull();
  });

  test("reads the allowed hosts as a comma-separated list of lower-case names", () => {
    const config = readProxyConfig({ FRONTEND_ALLOWED_HOSTS: " Research.Internal , 10.0.0.5,, " });

    expect(config.allowedHosts).toEqual(["research.internal", "10.0.0.5"]);
  });

  test("drops a port written after an allowed host, which would otherwise never match", () => {
    const config = readProxyConfig({ FRONTEND_ALLOWED_HOSTS: "research.internal:3000,[::1]:3000,*" });

    expect(config.allowedHosts).toEqual(["research.internal", "[::1]", "*"]);
  });

  test("falls back to the local hosts when the allowed hosts are blank", () => {
    const config = readProxyConfig({ FRONTEND_ALLOWED_HOSTS: " , " });

    expect(config.allowedHosts).toEqual(DEFAULT_ALLOWED_HOSTS);
  });
});
