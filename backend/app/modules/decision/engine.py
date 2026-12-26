"""交易決策引擎：把規則引擎提出的 Setup 變成 BUY / SELL / WAIT / REJECT。

模型的預測在這裡**只能否決**，不能促成交易：一筆單要成立，必須依序通過

1. `setup_rules`：規則引擎認定這個 Setup 成立（必要條件都符合、沒有踩到排除條件）。
2. `market_conditions`：方向、交易時段、市場狀態符合設定的範圍。
3. `risk_reward`：依預計的進場價，風險報酬比達到下限。
4. `stop_loss`：停損在正確的一側、距離不會太近或太遠，而且在預估的強平價之前。
5. `model_filter`：有設定模型時，每個模型的分數都達到門檻（沒有分數就當作沒過）。
   `llm_review`：有設定 LLM 審查時，這個 Setup 必須已經審查通過（沒有紀錄就當作沒過）。
   沒有設定時不會有這一項檢查。
6. `position_size`：依風險與合約規格算得出可以下的張數。
7. `risk_limits`：通過獨立的風險引擎（每日虧損、回撤、持倉數、曝險、槓桿、連敗、相關部位）。

任何一步沒過就停下來，後面的不再檢查。前六步沒過是 REJECT（這筆交易本身不該做）；
只有風險引擎因為**帳戶目前的狀態**擋下來時是 WAIT（交易本身沒問題，現在不能做）。
模型的分數再高、LLM 再有把握，也不會跳過前面或後面的任何一步。

引擎沒有狀態，也不讀取任何未來的資料：輸入全部是決策當下已經知道的事。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from app.core.trading import TradeDirection
from app.modules.datasets.recipe import SampleFilters
from app.modules.datasets.regime import Regime
from app.modules.risk_management.contract import ContractSpec
from app.modules.risk_management.engine import (
    Exposure,
    OrderProposal,
    RiskEngine,
    RiskVerdict,
)
from app.modules.risk_management.sizing import (
    PositionSize,
    SizeRequest,
    SizingConfig,
    SizingRejection,
    size_position,
)
from app.modules.risk_management.state import RiskState
from app.modules.setups.types import DetectedSetup, SetupStatus

MAX_RISK_REWARD = 100.0
MAX_PCT = 100.0
FULL_MARGIN_PCT = 100.0


class Action(StrEnum):
    BUY = "buy"
    SELL = "sell"
    WAIT = "wait"
    """交易本身通過檢查，但帳戶目前的狀態不允許開新倉。"""
    REJECT = "reject"
    """這筆交易本身沒有通過檢查。"""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class DecisionRules:
    min_risk_reward: float = 1.0
    min_stop_distance_pct: float = 0.05
    """停損距離進場價至少幾 %。太近的停損會被正常的價格跳動掃掉，成本也會吃掉大部分的風險預算。"""
    max_stop_distance_pct: float = 10.0
    liquidation_buffer_pct: float = 20.0
    """停損距離最多只能用掉「到預估強平價的距離」的 (100 − 這個值)%，留下緩衝。"""
    filters: SampleFilters = field(default_factory=SampleFilters)

    def __post_init__(self) -> None:
        numbers = (
            self.min_risk_reward,
            self.min_stop_distance_pct,
            self.max_stop_distance_pct,
            self.liquidation_buffer_pct,
        )
        _require(all(math.isfinite(value) for value in numbers), "決策規則的數值必須是有限的")
        _require(
            0 < self.min_risk_reward <= MAX_RISK_REWARD,
            f"min_risk_reward 必須大於 0 而且不超過 {MAX_RISK_REWARD:g}",
        )
        _require(
            0 <= self.min_stop_distance_pct < self.max_stop_distance_pct <= MAX_PCT,
            f"必須是 0 <= min_stop_distance_pct < max_stop_distance_pct <= {MAX_PCT:g}",
        )
        _require(
            0 <= self.liquidation_buffer_pct < MAX_PCT,
            f"liquidation_buffer_pct 必須 >= 0 而且小於 {MAX_PCT:g}",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_risk_reward": self.min_risk_reward,
            "min_stop_distance_pct": self.min_stop_distance_pct,
            "max_stop_distance_pct": self.max_stop_distance_pct,
            "liquidation_buffer_pct": self.liquidation_buffer_pct,
            "filters": self.filters.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class TradeIdea:
    """規則引擎提出的一筆交易，加上它成立當下的市場狀態與預計的價位。"""

    setup: DetectedSetup
    sessions: tuple[str, ...]
    regime: Regime
    entry_price: float
    """預計的進場價：限價單是掛單價，市價單是當下的價格，觸價單是觸發價。"""
    stop_loss: float
    take_profit: float


@dataclass(frozen=True, slots=True)
class ModelScore:
    name: str
    score: float | None
    """模型的分數（分類模型是校準後的停利機率，迴歸模型是預測的淨損益 R）；算不出來時為 None。"""
    threshold: float

    @property
    def passes(self) -> bool:
        """分數達到門檻。沒有分數、或分數不是有限的數值，都當作沒有通過。"""
        return self.score is not None and math.isfinite(self.score) and self.score >= self.threshold


@dataclass(frozen=True, slots=True)
class SetupReview:
    """Agent 對一個 Setup 的審查結果。只能否決：通過也不會跳過其他檢查。"""

    is_approved: bool
    detail: str


@dataclass(frozen=True, slots=True)
class AccountView:
    """決策當下的帳戶狀態。"""

    now: datetime
    equity: float
    available_margin: float
    leverage: float
    risk_state: RiskState
    exposures: tuple[Exposure, ...]


@dataclass(frozen=True, slots=True)
class CostEstimate:
    """預估的交易成本（手續費 + 滑價 + 點差），以成交價的百分比表示。只用來決定部位大小。"""

    entry_pct: float = 0.0
    stop_exit_pct: float = 0.0

    def per_unit(self, entry_price: float, stop_price: float) -> float:
        return (entry_price * self.entry_pct + stop_price * self.stop_exit_pct) / 100.0


@dataclass(frozen=True, slots=True)
class DecisionCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class Decision:
    action: Action
    reason: str | None
    """沒有通過的那一項檢查的名稱（風險引擎擋下時是 `risk_limits:<限制名稱>`）；下單時為 None。"""
    checks: tuple[DecisionCheck, ...]
    """依序做過的檢查；停在第一個沒過的。"""
    size: PositionSize | None = None
    risk: RiskVerdict | None = None

    @property
    def is_order(self) -> bool:
        return self.action in (Action.BUY, Action.SELL)


class DecisionEngine:
    def __init__(self, rules: DecisionRules, sizing: SizingConfig, risk: RiskEngine) -> None:
        self.rules = rules
        self.sizing = sizing
        self.risk = risk

    def decide(
        self,
        idea: TradeIdea,
        account: AccountView,
        spec: ContractSpec,
        *,
        scores: Sequence[ModelScore] = (),
        costs: CostEstimate = CostEstimate(),
        review: SetupReview | None = None,
    ) -> Decision:
        """`review`：有設定 LLM 審查時才給；沒有給就完全沒有這一項檢查。"""
        checks: list[DecisionCheck] = []
        for check in (
            lambda: self._setup_rules(idea),
            lambda: self._market_conditions(idea),
            lambda: self._risk_reward(idea),
            lambda: self._stop_loss(idea, account.leverage),
            lambda: self._model_filter(scores),
        ):
            result = check()
            checks.append(result)
            if not result.passed:
                return Decision(Action.REJECT, result.name, tuple(checks))
        if review is not None:
            checks.append(DecisionCheck("llm_review", review.is_approved, review.detail))
            if not review.is_approved:
                return Decision(Action.REJECT, "llm_review", tuple(checks))
        return self._size_and_limits(idea, account, spec, costs, checks)

    # ---- 規則與模型 ----
    @staticmethod
    def _setup_rules(idea: TradeIdea) -> DecisionCheck:
        setup = idea.setup
        if setup.status is SetupStatus.VALID:
            return DecisionCheck("setup_rules", True, "規則引擎認定這個 Setup 成立")
        problems = (*setup.failed_required, *setup.hit_exclusions)
        detail = f"Setup 的狀態是 {setup.status.value}：{'、'.join(problems) or '沒有通過規則'}"
        return DecisionCheck("setup_rules", False, detail)

    def _market_conditions(self, idea: TradeIdea) -> DecisionCheck:
        accepted = self.rules.filters.accepts(idea.setup.direction, idea.sessions, idea.regime)
        detail = (
            "方向、時段與市場狀態都在設定的範圍內"
            if accepted
            else "方向、時段或市場狀態不在設定的範圍內（市場狀態未知也算不符合）"
        )
        return DecisionCheck("market_conditions", accepted, detail)

    def _risk_reward(self, idea: TradeIdea) -> DecisionCheck:
        sign = idea.setup.direction.sign
        risk = (idea.entry_price - idea.stop_loss) * sign
        reward = (idea.take_profit - idea.entry_price) * sign
        if not (math.isfinite(risk) and math.isfinite(reward)) or risk <= 0 or reward <= 0:
            detail = "依預計的進場價，停損、進場、停利的順序不合理（價格可能已經越過停利或停損）"
            return DecisionCheck("risk_reward", False, detail)
        ratio = reward / risk
        detail = f"風險報酬比 {ratio:.2f}（下限 {self.rules.min_risk_reward:g}）"
        return DecisionCheck("risk_reward", ratio >= self.rules.min_risk_reward, detail)

    def _stop_loss(self, idea: TradeIdea, leverage: float) -> DecisionCheck:
        distance = abs(idea.entry_price - idea.stop_loss) / idea.entry_price * 100.0
        rules = self.rules
        if distance < rules.min_stop_distance_pct:
            detail = f"停損距離 {distance:.3f}% 小於下限 {rules.min_stop_distance_pct:g}%"
            return DecisionCheck("stop_loss", False, detail)
        if distance > rules.max_stop_distance_pct:
            detail = f"停損距離 {distance:.3f}% 大於上限 {rules.max_stop_distance_pct:g}%"
            return DecisionCheck("stop_loss", False, detail)
        # 逐倉保證金被虧完的距離大約是 100% ÷ 槓桿；停損必須在那之前，而且留下緩衝
        liquidation = FULL_MARGIN_PCT / leverage * (1 - rules.liquidation_buffer_pct / 100.0)
        if distance > liquidation:
            detail = (
                f"停損距離 {distance:.3f}% 太接近 {leverage:g} 倍槓桿的預估強平距離"
                f"（最多 {liquidation:.3f}%）"
            )
            return DecisionCheck("stop_loss", False, detail)
        return DecisionCheck("stop_loss", True, f"停損距離 {distance:.3f}%")

    @staticmethod
    def _model_filter(scores: Sequence[ModelScore]) -> DecisionCheck:
        if not scores:
            return DecisionCheck("model_filter", True, "沒有設定模型過濾")
        for item in scores:
            if item.passes:
                continue
            if item.score is None or not math.isfinite(item.score):
                detail = f"{item.name} 沒有給出分數，視為沒有通過"
            else:
                detail = f"{item.name} 的分數 {item.score:.4f} 低於門檻 {item.threshold:g}"
            return DecisionCheck("model_filter", False, detail)
        shown = "、".join(f"{item.name} {item.score:.4f}" for item in scores)
        return DecisionCheck("model_filter", True, f"模型分數都達到門檻：{shown}")

    # ---- 部位大小與風險限制 ----
    def _size_and_limits(
        self,
        idea: TradeIdea,
        account: AccountView,
        spec: ContractSpec,
        costs: CostEstimate,
        checks: list[DecisionCheck],
    ) -> Decision:
        request = SizeRequest(
            equity=account.equity,
            available_margin=account.available_margin,
            entry_price=idea.entry_price,
            stop_price=idea.stop_loss,
            leverage=account.leverage,
            cost_per_unit=costs.per_unit(idea.entry_price, idea.stop_loss),
        )
        size = size_position(spec, self.sizing, request)
        if isinstance(size, SizingRejection):
            checks.append(DecisionCheck("position_size", False, size.detail))
            return Decision(Action.REJECT, "position_size", tuple(checks))
        capped = "（受保證金限制，比風險預算小）" if size.is_capped_by_margin else ""
        detail = f"{size.contracts:g} 張，預計風險 {size.risk_amount:.2f}{capped}"
        checks.append(DecisionCheck("position_size", True, detail))

        direction = idea.setup.direction
        verdict = self.risk.evaluate(
            OrderProposal(
                symbol=idea.setup.symbol,
                direction=direction,
                notional=size.notional,
                risk_amount=size.risk_amount,
                leverage=account.leverage,
            ),
            now=account.now,
            equity=account.equity,
            state=account.risk_state,
            exposures=account.exposures,
            exchange_max_leverage=spec.max_leverage,
        )
        failure = verdict.first_failure
        if failure is not None:
            checks.append(DecisionCheck("risk_limits", False, failure.detail))
            action = Action.REJECT if failure.scope == "order" else Action.WAIT
            return Decision(action, f"risk_limits:{failure.name}", tuple(checks), size, verdict)
        checks.append(DecisionCheck("risk_limits", True, "通過所有風險限制"))
        action = Action.BUY if direction is TradeDirection.LONG else Action.SELL
        return Decision(action, None, tuple(checks), size, verdict)
