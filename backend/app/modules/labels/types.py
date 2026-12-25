"""Triple Barrier 標籤的型別。全部不可變。

標籤是整個平台唯一可以使用「計畫成立之後」K 線的地方，所以每個結果都帶著它的界線：
`TradePlan.detected_at` 之前的 K 線不會被使用，`LabelResult.label_end_time` 之後的 K 線也不會。
特徵只能使用 `detected_at` 當下已經知道的資料，不可以讀取這裡的任何欄位。
"""

import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, get_args

from app.core.trading import TradeDirection

LABEL_VERSION = "1.0.0"
"""標籤判定規則的版本。規則（成交、先後、成本、幅度的算法）有任何改變都要更新，
舊版本產生的標籤才不會與新版本的混在一起。"""

FillRule = Literal["touch", "through"]


class LabelOutcome(StrEnum):
    TP_FIRST = "tp_first"
    """成交之後先到停利。"""
    SL_FIRST = "sl_first"
    """成交之後先到停損（包含「無法分辨先後、保守視為停損」）。"""
    TIME_EXPIRED = "time_expired"
    """持有到時間上限，兩邊都沒到。"""
    CANCELLED = "cancelled"
    """沒有成交：等待期限內沒有到進場價，或進場之前價格先到了停利。"""
    INVALID_SETUP = "invalid_setup"
    """計畫本身不合理（例如停損在進場價的錯誤一側）。"""
    INCOMPLETE = "incomplete"
    """資料不夠：結果還不知道。有更多 K 線之後要重新產生。"""


class LabelResolution(StrEnum):
    """結果是依據什麼判定的。值是固定的字串，可以直接存進資料集。"""

    BAR = "bar"
    """單根 K 線就能判定（那一根只碰到停損或只碰到停利）。"""
    LOWER_TIMEFRAME = "lower_timeframe"
    """同一根 K 線內有先後問題，靠小週期 K 線分辨出來。"""
    CONSERVATIVE_SAME_BAR = "conservative_same_bar"
    """同一根 K 線（或同一根小週期 K 線）內無法分辨先後，保守視為停損。"""
    TIME_LIMIT = "time_limit"
    NOT_FILLED = "not_filled"
    TARGET_BEFORE_ENTRY = "target_before_entry"
    INVALID_PLAN = "invalid_plan"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True, slots=True)
class TradePlan:
    """一筆限價進場的交易計畫。

    這裡不檢查內容是否合理：不合理的計畫要能建立出來，由 `generate_label` 標成
    `INVALID_SETUP`，資料集才能記錄它。
    """

    direction: TradeDirection
    entry_price: float
    stop_loss: float
    take_profit: float
    reference_price: float
    """計畫成立當下的價格（完成型態那根 K 線的收盤價）。

    用來判斷停利是不是還在價格前方：回撤型進場的停利常常介於進場價與現價之間，
    成立時價格就已經越過它，這時「還沒成交就先到停利」的取消規則不適用。
    """
    detected_at: datetime
    """計畫成立的時刻（必須帶時區）。只有 `open_time >= detected_at` 的 K 線可以用來成交。"""
    max_entry_bars: int
    """最多等幾根 K 線成交（>= 1）。"""
    max_holding_bars: int
    """成交那一根之後最多再持有幾根（>= 1）。"""


@dataclass(frozen=True, slots=True)
class LabelConfig:
    fill_rule: FillRule = "through"
    """限價單（進場與停利）怎樣才算成交。

    `touch`：價格碰到就算；`through`：必須越過（剛好碰到不算，保守）。停損是觸價單，碰到就出場。
    """
    cost_per_side_pct: float = 0.0
    """每一邊的成本（手續費 + 滑價），以成交價的百分比表示。進場與出場各算一次。"""

    def __post_init__(self) -> None:
        if self.fill_rule not in get_args(FillRule):
            raise ValueError(f"fill_rule 必須是 touch 或 through（收到 {self.fill_rule!r}）")
        if not math.isfinite(self.cost_per_side_pct) or self.cost_per_side_pct < 0:
            raise ValueError("cost_per_side_pct 必須是 >= 0 的有限數值")


@dataclass(frozen=True, slots=True)
class LabelResult:
    """一筆交易計畫的結果。沒有成交、計畫不合理、或結果還不知道時，交易相關的欄位都是 None。"""

    outcome: LabelOutcome
    is_win: bool | None
    """`TP_FIRST` → True；`SL_FIRST` / `TIME_EXPIRED` → False（即使到期時是賺的）；其餘 None。"""
    entry_time: datetime | None
    """成交那一根 K 線的收盤時間；成交是靠小週期資料找出來的時候，是那根小週期 K 線的收盤時間。"""
    exit_time: datetime | None
    """出場那一根 K 線（或小週期 K 線）的收盤時間。"""
    exit_price: float | None
    realized_r: float | None
    """以初始風險（|進場價 - 停損|）為單位的損益，未扣成本。"""
    realized_r_net: float | None
    """扣掉進出兩邊成本之後的損益（R）。"""
    mfe_r: float | None
    """成交到出場之間的最大有利幅度（R，>= 0）。"""
    mae_r: float | None
    """成交到出場之間的最大不利幅度（R，以正數表示，>= 0）。"""
    bars_to_entry: int | None
    """從第一根可用的 K 線算起，第幾根成交（第一根 = 1）。"""
    bars_held: int | None
    """成交那一根之後又經過幾根才出場（同一根出場 = 0）。"""
    seconds_to_exit: float | None
    """`exit_time - entry_time`。"""
    label_end_time: datetime | None
    """結果「變成已知」的時刻：出場 / 取消 / 到期那一根**標籤時間框架** K 線的收盤時間。

    靠小週期資料判定時，`exit_time` 可以比它早，但要不要查小週期、查出來能不能用，都要等
    整根 K 線收盤才知道，所以這裡一律是整根 K 線的收盤時間。這個時刻之後的 K 線不會影響結果；
    資料集切分用它來避免標籤區間跨越訓練 / 測試的邊界。`INCOMPLETE` 與 `INVALID_SETUP` 為 None。
    """
    resolution: LabelResolution
    notes: tuple[str, ...]
    """給人看的補充說明：保守假設、跳空、小週期資料不能用的原因、K 線缺漏。"""

    @property
    def time_to_tp(self) -> float | None:
        """成交到停利經過的秒數；結果不是 `TP_FIRST` 時為 None。"""
        return self.seconds_to_exit if self.outcome is LabelOutcome.TP_FIRST else None

    @property
    def time_to_sl(self) -> float | None:
        """成交到停損經過的秒數；結果不是 `SL_FIRST` 時為 None。"""
        return self.seconds_to_exit if self.outcome is LabelOutcome.SL_FIRST else None
