// @vitest-environment happy-dom
import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { fill, postedBody, press } from "@/test/formActions";
import { renderWithProviders } from "@/test/renderWithProviders";
import {
  BACKEND_UNREACHABLE_RESPONSE,
  stubBackend,
  successResponse,
  type StubResponse,
} from "@/test/stubBackend";
import type { ResearchCatalog } from "@/types/research";

import { ExperimentPage } from "./ExperimentPage";
import { ResearchDashboard } from "./ResearchDashboard";
import { INITIAL_RESEARCH_VALUES, readResearchForm } from "./researchFormValues";
import {
  describePattern,
  describeVariant,
  formatP,
  formatPointRange,
  formatPoints,
  presentResearchVerdict,
} from "./researchLabels";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => import("@/test/LinkStub"));
afterEach(() => vi.unstubAllGlobals());

const ROOT = "/api/v1/research";
const LIST = `${ROOT}/experiments?limit=200`;
const CREATE = `${ROOT}/experiments`;
const HOLDOUT = `${ROOT}/holdout`;
const ONE = `${ROOT}/experiments/e1`;

const number = { kind: "number" as const, low: 0, high: 10, choices: [] };
const CATALOG: ResearchCatalog = {
  version: "1.0.0",
  patterns: [{ key: "bos_displacement", label: "帶 Displacement 的 BOS" }],
  timeframes: ["1H", "4H"],
  features: [
    { key: "body_atr", label: "實體大小", description: "實體是 ATR 的幾倍", ...number },
    {
      key: "higher_trend",
      label: "大週期趨勢",
      description: "4H 看 1D",
      kind: "choice",
      low: null,
      high: null,
      choices: ["aligned", "against"],
    },
    {
      key: "after_sweep",
      label: "先掃過流動性",
      description: "最近 10 根",
      kind: "flag",
      low: null,
      high: null,
      choices: [],
    },
  ],
  policy: {
    significance: 0.05,
    min_events: 100,
    min_holdout_events: 30,
    max_variants: 2,
    max_conditions: 2,
    max_trials: 200,
  },
  development: { key: "dev", label: "看過的", symbols: ["BTC"] },
  holdout: { key: "sealed", label: "現貨 2018～2019", symbols: ["BTC"] },
  is_holdout_used: false,
  used_trials: 12,
};
const PASSED = {
  verdict: "candidate",
  effect: {
    count: 210,
    hit_rate: 0.64,
    expected_rate: 0.5,
    difference: 0.14,
    low: 0.06,
    high: 0.22,
    p_value: 0.0001,
  },
  improvement: { difference: 0.05, low: -0.01, high: 0.11, p_value: 0.02 },
  years: [{ year: 2021, count: 40, difference: -0.03 }],
  adjusted_p: 0.0002,
  improvement_adjusted_p: 0.04,
  failures: [],
};
const MISSED = {
  ...PASSED,
  verdict: "rejected",
  improvement: null,
  improvement_adjusted_p: null,
  years: [],
  failures: ["edge", "years"],
};
const EXPERIMENT = {
  id: "e1",
  name: "strong-body",
  hypothesis: "實體越大，之後比較會延續",
  pattern: "bos_displacement",
  timeframe: "4H",
  variants: [[{ feature: "body_atr", op: "gte", value: 2 }], []],
  trial_count: 2,
  digest: "abcdef0123456789",
  candidate_count: 1,
  status: "succeeded",
  results: [PASSED, MISSED],
  error_message: null,
  requested_by: "admin",
  created_at: "2026-12-27T00:00:00Z",
  started_at: "2026-12-27T00:00:01Z",
  finished_at: "2026-12-27T00:00:20Z",
};
const FAILED = {
  ...EXPERIMENT,
  id: "e2",
  name: "broken",
  status: "failed",
  results: null,
  candidate_count: null,
  error_message: "找不到研究資料",
};
const RUN = {
  ...EXPERIMENT,
  id: "h1",
  data_key: "sealed",
  candidates: [
    {
      experiment_id: "e1",
      experiment_name: "strong-body",
      pattern: "bos_displacement",
      timeframe: "4H",
      conditions: EXPERIMENT.variants[0],
    },
  ],
  results: [{ ...PASSED, verdict: "supported", failures: undefined }],
};

function renderDashboard(routes: Record<string, StubResponse> = {}) {
  const fetchMock = stubBackend({
    [`${ROOT}/catalog`]: successResponse(CATALOG),
    [LIST]: successResponse([EXPERIMENT, FAILED]),
    [HOLDOUT]: successResponse(null),
    ...routes,
  });
  renderWithProviders(<ResearchDashboard />);
  return fetchMock;
}

describe("ResearchDashboard", () => {
  test("lists every experiment, including the ones that did not work", async () => {
    renderDashboard();

    expect(await screen.findByText("1 組通過，待驗收")).toBeTruthy();
    expect(screen.getByText("找不到研究資料")).toBeTruthy();
    expect(await screen.findByText("已經試過 12 組條件，上限 200 組。")).toBeTruthy();
    expect(screen.getAllByText("4H · 帶 Displacement 的 BOS")).toHaveLength(2);
  });

  test("explains when nothing can be loaded", async () => {
    renderDashboard({
      [LIST]: BACKEND_UNREACHABLE_RESPONSE,
      [HOLDOUT]: BACKEND_UNREACHABLE_RESPONSE,
      [`${ROOT}/catalog`]: BACKEND_UNREACHABLE_RESPONSE,
    });

    expect(await screen.findByText("無法取得實驗")).toBeTruthy();
    expect(await screen.findByText("無法取得封存資料的狀態")).toBeTruthy();
    expect(await screen.findByText("無法取得可以研究的條件")).toBeTruthy();
  });

  test("registers a hypothesis with its conditions after confirming", async () => {
    push.mockClear();
    const fetchMock = renderDashboard({ [CREATE]: successResponse({ ...EXPERIMENT, id: "new" }) });
    await screen.findByLabelText("實驗的名稱");

    press("登記並開始");
    expect(screen.getByText("請選擇特徵。")).toBeTruthy();
    expect(screen.getByText(/請至少寫 10 個字/)).toBeTruthy();

    fill("實驗的名稱", "sweep-first");
    fill("假設", "先掃過流動性再突破，力道應該比較真實");
    fill("型態", "bos_displacement");
    fill("時間框架", "4H");
    fill("特徵", "body_atr");
    fill("比較", "gte");
    fill(/^數值/, "2.5");
    press("第 1 組加條件");
    expect(screen.queryByRole("button", { name: "第 1 組加條件" })).toBeNull();
    press("再加一組條件");
    expect(screen.queryByRole("button", { name: "再加一組條件" })).toBeNull();
    press("移除第 2 組");
    const extra = screen.getAllByRole("button", { name: "移除這個條件" })[1];
    extra?.click();
    await waitFor(() => expect(screen.getAllByLabelText("特徵")).toHaveLength(1));

    press("登記並開始");
    expect(screen.getByText(/沒有通過的也會留著/)).toBeTruthy();
    press("確定登記");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/research/new"));
    expect(postedBody(fetchMock, CREATE)).toEqual({
      name: "sweep-first",
      hypothesis: "先掃過流動性再突破，力道應該比較真實",
      pattern: "bos_displacement",
      timeframe: "4H",
      variants: [[{ feature: "body_atr", op: "gte", value: 2.5 }]],
    });
  });
});

describe("the sealed data", () => {
  test("can be opened only with chosen experiments and after confirming", async () => {
    const fetchMock = renderDashboard();
    const choice = await screen.findByRole("checkbox", { name: /strong-body/ });
    const open = screen.getByRole("button", { name: "打開封存資料" });
    expect(open.hasAttribute("disabled")).toBe(true);
    expect(screen.queryByRole("checkbox", { name: /broken/ })).toBeNull();

    choice.click();
    await waitFor(() => expect(open.hasAttribute("disabled")).toBe(false));
    press("打開封存資料");
    expect(postedBody(fetchMock, HOLDOUT)).toBeUndefined();
    press("確定打開");
    await waitFor(() =>
      expect(postedBody(fetchMock, HOLDOUT)).toEqual({ experiment_ids: ["e1"], confirm: true }),
    );
  });

  test("shows the final verdicts and cannot be opened again", async () => {
    renderDashboard({ [HOLDOUT]: successResponse(RUN) });

    const results = within(await screen.findByRole("list", { name: "驗收結果" }));
    expect(results.getByText("成立")).toBeTruthy();
    expect(await results.findByText("4H 帶 Displacement 的 BOS：實體大小 ≥ 2")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "打開封存資料" })).toBeNull();
  });

  test("can finish an examination that was interrupted", async () => {
    const retry = `${HOLDOUT}/retry`;
    const fetchMock = renderDashboard({
      [HOLDOUT]: successResponse({
        ...RUN,
        status: "failed",
        results: null,
        error_message: "中斷",
      }),
      [retry]: successResponse(RUN),
    });

    expect(await screen.findByText("中斷")).toBeTruthy();
    press("重跑驗收");
    press("確定重試");
    await waitFor(() => expect(postedBody(fetchMock, retry)).toBeNull());
  });

  test("says so when there is nothing to examine", async () => {
    renderDashboard({ [LIST]: successResponse([]) });
    expect(await screen.findByText("目前沒有通過的條件可以送驗。")).toBeTruthy();
    expect(await screen.findByText("還沒有任何實驗。")).toBeTruthy();
  });
});

describe("ExperimentPage", () => {
  const renderPage = (experiment: object, routes: Record<string, StubResponse> = {}) => {
    const fetchMock = stubBackend({
      [`${ROOT}/catalog`]: successResponse(CATALOG),
      [ONE]: successResponse(experiment),
      ...routes,
    });
    renderWithProviders(<ExperimentPage experimentId="e1" />);
    return fetchMock;
  };

  test("shows what was registered and how every set of conditions did", async () => {
    renderPage(EXPERIMENT);

    expect(await screen.findByText("實體越大，之後比較會延續")).toBeTruthy();
    expect(await screen.findByText("實體大小 ≥ 2")).toBeTruthy();
    expect(screen.getByText("不加條件（型態本身）")).toBeTruthy();
    expect(screen.getByText("沒有明顯比隨機時刻好；不是大多數年份都有效。")).toBeTruthy();
    expect(screen.getAllByText("+6.0～+22.0")).toHaveLength(2);
    expect(screen.getByText("-1.0～+11.0")).toBeTruthy();
  });

  test("can rerun an experiment that did not finish", async () => {
    const fetchMock = renderPage(
      { ...FAILED, id: "e1" },
      { [`${ONE}/retry`]: successResponse(EXPERIMENT) },
    );

    expect(await screen.findByText("找不到研究資料")).toBeTruthy();
    press("重跑實驗");
    press("確定重試");
    await waitFor(() => expect(postedBody(fetchMock, `${ONE}/retry`)).toBeNull());
  });
});

describe("readResearchForm", () => {
  const condition = (id: number, feature: string, op: string, value: string) => ({
    id,
    feature,
    op,
    value,
  });
  const VALID = {
    name: "x1",
    hypothesis: "先掃過流動性再突破，力道比較真實",
    pattern: "bos_displacement",
    timeframe: "4H",
    variants: [
      {
        id: 0,
        conditions: [
          condition(1, "body_atr", "gte", "2.5"),
          condition(2, "after_sweep", "", "false"),
          condition(3, "higher_trend", "", "aligned"),
        ],
      },
      { id: 4, conditions: [] },
    ],
  };
  const withConditions = (...groups: ReturnType<typeof condition>[][]) => ({
    ...VALID,
    variants: groups.map((conditions, index) => ({ id: 100 + index, conditions })),
  });

  test("builds the request the backend expects", () => {
    expect(readResearchForm(VALID, CATALOG).request?.variants).toEqual([
      [
        { feature: "body_atr", op: "gte", value: 2.5 },
        { feature: "after_sweep", op: "eq", value: false },
        { feature: "higher_trend", op: "eq", value: "aligned" },
      ],
      [],
    ]);
  });

  test("points at the condition that is incomplete", () => {
    const { request, conditionErrors } = readResearchForm(
      withConditions([
        condition(1, "body_atr", "", "2"),
        condition(2, "body_atr", "lte", "99"),
        condition(3, "after_sweep", "", ""),
      ]),
      CATALOG,
    );
    expect(request).toBeNull();
    expect(conditionErrors).toEqual({
      1: "請選擇至少或至多。",
      2: "請填 0 到 10 的數字。",
      3: "請選擇內容。",
    });
  });

  test("refuses repeated conditions and repeated sets", () => {
    const strong = condition(1, "body_atr", "gte", "2");
    const twice = withConditions([strong, condition(2, "body_atr", "gte", "3")]);
    expect(readResearchForm(twice, CATALOG).errors.variants).toMatch(/只能出現一次/);
    const same = withConditions([strong], [{ ...strong, id: 2 }]);
    expect(readResearchForm(same, CATALOG).errors.variants).toBe("有兩組條件的內容相同。");
    const { errors } = readResearchForm(INITIAL_RESEARCH_VALUES, CATALOG);
    expect(Object.keys(errors)).toEqual(["name", "hypothesis", "pattern", "timeframe"]);
  });
});

test("labels fall back to the raw value instead of hiding it", () => {
  expect(describePattern("new_pattern", undefined)).toBe("new_pattern");
  expect(describeVariant([{ feature: "x", op: "lte", value: 1 }], undefined)).toBe("x ≤ 1");
  expect(
    describeVariant(
      [
        { feature: "after_sweep", op: "eq", value: true },
        { feature: "higher_trend", op: "eq", value: "against" },
      ],
      CATALOG,
    ),
  ).toBe("先掃過流動性：是，而且 大週期趨勢：逆著大週期");
  expect(presentResearchVerdict("other")).toEqual({ label: "other", tone: "muted" });
  expect([formatPoints(null), formatPoints(-0.031), formatP(null), formatP(0.2)]).toEqual([
    "—",
    "-3.1",
    "—",
    "0.200",
  ]);
  expect(formatPointRange({ low: null, high: null })).toBe("—");
});
