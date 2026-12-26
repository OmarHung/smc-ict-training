// @vitest-environment happy-dom
import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { AGENT_PATHS, PAID_OPTIONS } from "@/test/agentFixtures";
import { BACKTEST_PATHS, RAW_OPTIONS } from "@/test/backtestFixtures";
import { fill, postedBody, press } from "@/test/formActions";
import {
  MEMORY_PATHS,
  RAW_EPISODE,
  RAW_EPISODE_DETAIL,
  RAW_MEMORY_SEARCH,
  RAW_REFLECTION,
  RAW_REFLECTION_DETAIL,
  RAW_REVIEW_EPISODE,
  RAW_REVIEW_EPISODE_DETAIL,
} from "@/test/knowledgeFixtures";
import { renderWithProviders } from "@/test/renderWithProviders";
import { stubBackend, successResponse, type StubResponse } from "@/test/stubBackend";

import { EpisodePage } from "./EpisodePage";
import { MemoryDashboard } from "./MemoryDashboard";
import { toEpisodeId } from "./MemorySearch";

vi.mock("next/link", () => import("@/test/LinkStub"));

afterEach(() => vi.unstubAllGlobals());

describe("MemoryDashboard", () => {
  const ROUTES = {
    [BACKTEST_PATHS.options]: successResponse(RAW_OPTIONS),
    [MEMORY_PATHS.episodes()]: successResponse([RAW_EPISODE, RAW_REVIEW_EPISODE]),
    [MEMORY_PATHS.episodes("&origin=review")]: successResponse([]),
    [MEMORY_PATHS.drafts]: successResponse([RAW_REFLECTION]),
    [MEMORY_PATHS.search("silver+bullet")]: successResponse(RAW_MEMORY_SEARCH),
    [MEMORY_PATHS.search("nothing")]: successResponse({
      episodes: [],
      summary: { matched_count: 0 },
    }),
  };

  test("lists the cases of both origins in their own words", async () => {
    stubBackend(ROUTES);
    renderWithProviders(<MemoryDashboard />);

    expect(await screen.findByText("-1.10 R")).toBeTruthy();
    expect(screen.getByText("賣出 Sell")).toBeTruthy();
    expect(screen.getByText("不做")).toBeTruthy();
    expect(screen.getByText("先到停利 TP first")).toBeTruthy();
    expect(await screen.findByText("有 1 份反思等待審核。")).toBeTruthy();
    expect(screen.getByRole("link", { name: "前往審核" }).getAttribute("href")).toBe(
      `/memory/${RAW_EPISODE.id}`,
    );
  });

  test("filters by origin and explains an empty result", async () => {
    stubBackend(ROUTES);
    renderWithProviders(<MemoryDashboard />);
    await screen.findByText("-1.10 R");

    fill("來源", "review");

    expect(await screen.findByText("沒有符合的案例。")).toBeTruthy();
  });

  test("searches the same index the agents use", async () => {
    stubBackend(ROUTES);
    renderWithProviders(<MemoryDashboard />);

    fill("想查的案例", "silver bullet");
    press("檢索");
    const results = await screen.findByRole("list", { name: "檢索結果" });
    expect(results.querySelector("a")?.getAttribute("href")).toBe(`/memory/${RAW_EPISODE.id}`);
    fill("想查的案例", "nothing");
    press("檢索");
    expect(await screen.findByText("沒有找到相關的案例。")).toBeTruthy();
  });

  test("reads the case id out of a search result", () => {
    expect(toEpisodeId("mem-abc")).toBe("abc");
    expect(toEpisodeId("abc")).toBe("abc");
  });
});

describe("EpisodePage", () => {
  const REFLECTION = MEMORY_PATHS.reflection(RAW_REFLECTION.id);

  function renderEpisode(overrides: Record<string, StubResponse> = {}) {
    const fetchMock = stubBackend({
      [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
      [MEMORY_PATHS.episode(RAW_EPISODE.id)]: successResponse(RAW_EPISODE_DETAIL),
      [`${MEMORY_PATHS.episode(RAW_EPISODE.id)}/reflections`]: successResponse(RAW_REFLECTION),
      [REFLECTION]: successResponse(RAW_REFLECTION_DETAIL),
      ...["approve", "reject", "revoke", "retry"].reduce(
        (routes, action) => ({
          ...routes,
          [`${REFLECTION}/${action}`]: successResponse(RAW_REFLECTION),
        }),
        {},
      ),
      ...overrides,
    });
    renderWithProviders(<EpisodePage episodeId={RAW_EPISODE.id} />);
    return fetchMock;
  }

  test("separates what was known from what happened later", async () => {
    renderEpisode();

    expect(await screen.findByRole("heading", { name: "後來的結果" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "當時的決定" })).toBeTruthy();
    expect(screen.getByText("-12.50")).toBeTruthy();
    expect(screen.getByText("風險報酬比 2.00")).toBeTruthy();
    expect(screen.getByText("進場當下的 Setup 依據")).toBeTruthy();
  });

  test("marks a hypothetical result and links to the report behind it", async () => {
    stubBackend({
      [AGENT_PATHS.options]: successResponse(PAID_OPTIONS),
      [MEMORY_PATHS.episode(RAW_REVIEW_EPISODE.id)]: successResponse(RAW_REVIEW_EPISODE_DETAIL),
    });
    renderWithProviders(<EpisodePage episodeId={RAW_REVIEW_EPISODE.id} />);

    expect(await screen.findByText(/這是假設照計畫下單的結果/)).toBeTruthy();
    expect(screen.getByText(/離線規則做的/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /LLM 當時的完整報告/ }).getAttribute("href")).toBe(
      "/agents/runs/run-1",
    );
  });

  test("approves a draft together with the reviewer's note", async () => {
    const fetchMock = renderEpisode();
    await screen.findByRole("button", { name: "核准這份反思" });

    fill("審核的補充說明", "字".repeat(2_001));
    press("核准這份反思");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fill("審核的補充說明", " 同意 ");
    press("核准這份反思");
    press("確定核准");

    await waitFor(() =>
      expect(postedBody(fetchMock, `${REFLECTION}/approve`)).toEqual({ note: "同意" }),
    );
  });

  test("rejects a draft without a note", async () => {
    const fetchMock = renderEpisode();
    await screen.findByRole("button", { name: "退回這份反思" });

    press("退回這份反思");
    press("確定退回");

    await waitFor(() =>
      expect(postedBody(fetchMock, `${REFLECTION}/reject`)).toEqual({ note: null }),
    );
  });

  test("revokes an approved reflection", async () => {
    const fetchMock = renderEpisode({
      [REFLECTION]: successResponse({
        ...RAW_REFLECTION_DETAIL,
        review_status: "approved",
        review_note: "同意",
      }),
    });
    await screen.findByRole("button", { name: "撤回這份反思" });

    expect(screen.getByText("同意")).toBeTruthy();
    press("撤回這份反思");
    press("確定撤回");
    await waitFor(() => expect(postedBody(fetchMock, `${REFLECTION}/revoke`)).toBeNull());
  });

  test("retries a failed reflection after the cost is confirmed", async () => {
    const fetchMock = renderEpisode({
      [REFLECTION]: successResponse({
        ...RAW_REFLECTION_DETAIL,
        status: "failed",
        review_status: null,
        report: null,
        transcript: null,
        error_message: "報告不合格",
      }),
    });
    await screen.findByRole("button", { name: "重試這份反思" });

    expect(screen.getByText("報告不合格")).toBeTruthy();
    press("重試這份反思");
    press("確定重試");
    await waitFor(() => expect(postedBody(fetchMock, `${REFLECTION}/retry`)).toBeNull());
  });

  test("asks the LLM to reflect only after the cost is confirmed", async () => {
    const path = `${MEMORY_PATHS.episode(RAW_EPISODE.id)}/reflections`;
    const fetchMock = renderEpisode();
    await screen.findByRole("button", { name: "請 LLM 反思" });

    fill(/token 上限/, "x");
    press("請 LLM 反思");
    expect(screen.getByText("請填大於 0 的整數。")).toBeTruthy();
    fill(/token 上限/, "50000");
    press("請 LLM 反思");
    expect(screen.getByRole("alertdialog").textContent).toContain("收費");
    expect(postedBody(fetchMock, path)).toBeUndefined();
    press("確定開始");
    await waitFor(() => expect(postedBody(fetchMock, path)).toEqual({ max_total_tokens: 50_000 }));
  });
});
