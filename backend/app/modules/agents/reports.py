"""Agent 的輸出格式：每個角色共用同一個信封（AgentReport），加上自己的 payload。

一律 `extra="forbid"`：多出來的欄位、不在清單裡的列舉值都算格式錯誤。
`references()` 列出 payload 引用了哪些識別碼；控制器會確認它們在工具結果裡真的出現過。
"""

import math
from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

REPORT_VERSION = "agent-report-v1"
Bias = Literal["bullish", "bearish", "neutral", "unknown"]


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("必須是有限的數值")
    return value


Text = Annotated[str, Field(max_length=2_000)]
Ref = Annotated[str, Field(min_length=1, max_length=128)]
Texts = Annotated[list[Text], Field(max_length=30)]
Refs = Annotated[list[Ref], Field(max_length=60)]
Number = Annotated[float, AfterValidator(_finite)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Payload(_Strict):
    def references(self) -> Iterable[str | None]:
        return ()


def _all(*groups: Iterable[str]) -> list[str]:
    return [item for group in groups for item in group]


# ---- 市場結構 ----
class TimeframeStructure(_Strict):
    timeframe: Text
    bias: Bias
    structure: Literal["HH_HL", "LH_LL", "range", "mixed", "unknown"]
    confirmed_swing_ids: Refs
    bos_ids: Refs
    choch_ids: Refs
    mss_ids: Refs
    dealing_range_id: Ref | None
    displacement_ids: Refs
    invalidations: Refs


class MarketStructurePayload(Payload):
    timeframes: Annotated[list[TimeframeStructure], Field(max_length=8)]
    htf_bias: Bias
    alignment: Literal["aligned", "mixed", "unknown"]

    def references(self) -> Iterable[str | None]:
        for item in self.timeframes:
            yield item.dealing_range_id
            yield from _all(
                item.confirmed_swing_ids,
                item.bos_ids,
                item.choch_ids,
                item.mss_ids,
                item.displacement_ids,
                item.invalidations,
            )


# ---- 流動性 ----
class LiquidityZone(_Strict):
    zone_id: Ref
    type: Literal["BSL", "SSL", "EQH", "EQL", "PDH", "PDL", "PWH", "PWL", "PMH", "PML", "OTHER"]
    state: Literal["active", "swept", "invalidated", "unknown"]
    distance_atr: Number | None


class LiquidityPayload(Payload):
    zones: Annotated[list[LiquidityZone], Field(max_length=40)]
    sweep_event_ids: Refs
    upside_target_ids: Refs
    downside_target_ids: Refs
    limitations: Texts

    def references(self) -> Iterable[str | None]:
        yield from (zone.zone_id for zone in self.zones)
        yield from _all(self.sweep_event_ids, self.upside_target_ids, self.downside_target_ids)


# ---- ICT 策略 ----
class ConditionResult(_Strict):
    name: Text
    result: Literal["met", "not_met", "unknown"]
    evidence_ids: Refs


class StrategyMatch(_Strict):
    setup_id: Ref
    definition_version: Text
    direction: Literal["long", "short"]
    state: Literal["candidate", "confirmed", "expired", "rejected", "unknown"]
    conditions: Annotated[list[ConditionResult], Field(max_length=40)]
    missing_conditions: Texts
    exclusions: Texts


class IctStrategyPayload(Payload):
    matches: Annotated[list[StrategyMatch], Field(max_length=10)]
    knowledge_refs: Refs
    waiting_for: Texts

    def references(self) -> Iterable[str | None]:
        yield from self.knowledge_refs
        for match in self.matches:
            yield match.setup_id
            yield from _all(*(item.evidence_ids for item in match.conditions))


# ---- 量化 ----
class Interval(_Strict):
    low: Number
    high: Number


class Estimate(_Strict):
    setup_id: Ref
    model_version: Text | None
    statistics_result_id: Ref | None
    prediction_result_id: Ref | None
    sample_count: Annotated[int, Field(ge=0)]
    fill_probability: Number | None
    tp_probability_given_fill: Number | None
    sl_probability_given_fill: Number | None
    timeout_probability_given_fill: Number | None
    expected_net_r: Number | None
    interval: Interval | None
    calibration_status: Literal["calibrated", "uncalibrated", "unknown"]


class QuantitativePayload(Payload):
    estimates: Annotated[list[Estimate], Field(max_length=10)]
    comparison_refs: Refs
    reliability: Literal["adequate", "limited", "insufficient"]
    warnings: Texts

    def references(self) -> Iterable[str | None]:
        yield from self.comparison_refs
        for item in self.estimates:
            yield from (item.setup_id, item.statistics_result_id, item.prediction_result_id)


# ---- 推理 ----
class Hypothesis(_Strict):
    hypothesis_id: Ref
    direction: Literal["long", "short", "neutral"]
    thesis: Text
    support_ids: Refs
    counter_ids: Refs
    testable_conditions: Texts
    invalidation_event_ids: Refs
    invalidation_conditions: Texts
    horizon: Text


class ReasoningPayload(Payload):
    hypotheses: Annotated[list[Hypothesis], Field(max_length=6)]
    preferred_hypothesis_id: Ref | None
    candidate_setup_ids: Refs
    wait_conditions: Texts
    evidence_sufficiency: Literal["sufficient", "limited", "insufficient"]

    def references(self) -> Iterable[str | None]:
        yield from self.candidate_setup_ids
        for item in self.hypotheses:
            yield from _all(item.support_ids, item.counter_ids, item.invalidation_event_ids)


# ---- 反證 ----
class Objection(_Strict):
    severity: Literal["blocking", "warning"]
    description: Text
    evidence_ids: Refs
    resolution: Text


class CriticPayload(Payload):
    verdict: Literal["pass", "caution", "block"]
    objections: Annotated[list[Objection], Field(max_length=20)]
    alternative_hypothesis_ids: Refs
    required_checks: Texts

    def references(self) -> Iterable[str | None]:
        return _all(*(item.evidence_ids for item in self.objections))

    @property
    def is_blocking(self) -> bool:
        """結論是 block，或列出了會阻擋的缺陷。兩者不一致時採取比較保守的那一個。"""
        return self.verdict == "block" or any(
            item.severity == "blocking" for item in self.objections
        )


# ---- 風險 ----
class Violation(_Strict):
    code: Text
    message: Text
    blocking: bool


class RiskPayload(Payload):
    risk_preview_id: Ref | None
    status: Literal["pass", "fail", "unknown"]
    violations: Annotated[list[Violation], Field(max_length=20)]
    approved_preview_quantity: Number | None
    max_estimated_loss: Number | None
    currency: Text | None
    adjustment_suggestions: Texts

    def references(self) -> Iterable[str | None]:
        yield self.risk_preview_id


# ---- 決策 ----
class DecisionPayload(Payload):
    decision: Literal["LONG", "SHORT", "WAIT", "REJECT"]
    setup_id: Ref | None
    hypothesis_id: Ref | None
    entry_plan_id: Ref | None
    risk_preview_id: Ref | None
    confidence_kind: Literal["calibrated_statistic", "qualitative", "unknown"]
    prediction_result_id: Ref | None
    expires_at: Text | None
    reason_codes: Texts
    invalidation_conditions: Texts
    required_next_events: Texts

    def references(self) -> Iterable[str | None]:
        return (
            self.setup_id,
            self.entry_plan_id,
            self.risk_preview_id,
            self.prediction_result_id,
        )


# ---- 反思 ----
class Explanation(_Strict):
    text: Text
    evidence_ids: Refs
    uncertainty: Text


class ReflectionPayload(Payload):
    trade_id: Ref
    original_decision_id: Ref
    outcome_id: Ref
    assessment: Literal["compliant", "rule_violation", "execution_issue", "data_issue", "ambiguous"]
    original_hypothesis_status: Literal["supported", "contradicted", "inconclusive"]
    observed_outcome_refs: Refs
    possible_explanations: Annotated[list[Explanation], Field(max_length=10)]
    research_proposals: Texts
    reflection_draft_id: Ref | None

    def references(self) -> Iterable[str | None]:
        yield from (self.trade_id, self.original_decision_id, self.outcome_id)
        yield self.reflection_draft_id
        yield from self.observed_outcome_refs
        yield from _all(*(item.evidence_ids for item in self.possible_explanations))


# ---- 信封 ----
class Claim(_Strict):
    claim: Text
    kind: Literal["observed", "rule_derived", "statistical", "inference", "hypothesis"]
    evidence_ids: Refs
    limitations: Texts


class AgentReport(_Strict):
    schema_version: Literal["agent-report-v1"]
    run_id: Text
    role: Text
    as_of: datetime
    status: Literal["ok", "insufficient_data", "error", "abstain"]
    summary: Text
    claims: Annotated[list[Claim], Field(max_length=30)]
    conflicts: Texts
    unknowns: Texts
    tool_result_ids: Refs
    payload: Payload

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class MarketStructureReport(AgentReport):
    role: Literal["market_structure"]
    payload: MarketStructurePayload


class LiquidityReport(AgentReport):
    role: Literal["liquidity"]
    payload: LiquidityPayload


class IctStrategyReport(AgentReport):
    role: Literal["ict_strategy"]
    payload: IctStrategyPayload


class QuantitativeReport(AgentReport):
    role: Literal["quantitative"]
    payload: QuantitativePayload


class ReasoningReport(AgentReport):
    role: Literal["reasoning"]
    payload: ReasoningPayload


class CriticReport(AgentReport):
    role: Literal["critic"]
    payload: CriticPayload


class RiskReport(AgentReport):
    role: Literal["risk"]
    payload: RiskPayload


class DecisionReport(AgentReport):
    role: Literal["decision"]
    payload: DecisionPayload


class SupportedDecisionIntent(_Strict):
    """Wire format for an explicit proposal or abstention on an evidence-supported plan."""

    action: Literal["LONG", "SHORT", "ABSTAIN"]
    rationale: Text
    evidence_ids: Refs
    concerns: Texts


class SingleAgentReport(AgentReport):
    role: Literal["single_agent"]
    payload: DecisionPayload


class ReflectionReport(AgentReport):
    role: Literal["reflection"]
    payload: ReflectionPayload


REVIEW_REPORTS: dict[str, type[AgentReport]] = {
    "market_structure": MarketStructureReport,
    "liquidity": LiquidityReport,
    "ict_strategy": IctStrategyReport,
    "quantitative": QuantitativeReport,
    "reasoning": ReasoningReport,
    "critic": CriticReport,
    "risk": RiskReport,
    "decision": DecisionReport,
    "single_agent": SingleAgentReport,
}
"""審查一個 Setup 時會用到的角色。"""

REFLECTION = "reflection"
REPORTS: dict[str, type[AgentReport]] = {**REVIEW_REPORTS, REFLECTION: ReflectionReport}
