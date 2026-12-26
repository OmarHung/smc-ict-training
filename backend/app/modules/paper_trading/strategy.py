"""模擬交易的策略設定：就是回測設定去掉時間範圍。

模擬交易與回測用同一個引擎，所以策略的每一段設定（商品、Setup 定義、規則設定、撮合與成本、
部位管理、帳戶、風險限制、決策規則、模型門檻）與回測完全相同，檢查的規則也相同。
不同的只有時間：開始時間是啟動當下由系統決定的，結束時間是每一次重算時「資料完整到的時刻」。

所以同一份策略設定可以直接拿去回測（補上 `start` 與 `end`），結果可以互相比較。
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.backtesting.config import FINGERPRINT_LENGTH, BacktestSpec
from app.modules.backtesting.spec_io import spec_from_dict

MAX_PAPER_AI_FILTERS = 1
RANGE_KEYS = ("start", "end")
# 檢查策略設定時暫時補上的時間範圍；不會被存下來，也不影響識別碼
_PLACEHOLDER_START = datetime(2020, 1, 1, tzinfo=UTC)
_PLACEHOLDER_END = _PLACEHOLDER_START + timedelta(days=1)


def parse_strategy(data: Mapping[str, Any]) -> BacktestSpec:
    """由呼叫端傳入的策略設定建立設定物件（時間範圍是佔位用的，請用 `session_spec` 取得實際的）。

    任何問題都以 `ValueError` 回報，訊息可以直接告訴使用者。
    """
    if not isinstance(data, Mapping):
        raise ValueError("策略設定必須是物件（欄位名稱對應到值）")
    if any(key in data for key in RANGE_KEYS):
        raise ValueError("模擬交易的策略設定不包含 start 與 end：開始時間是啟動當下由系統決定的")
    spec = session_spec(data, start=_PLACEHOLDER_START, end=_PLACEHOLDER_END)
    if spec.llm_reviews:
        raise ValueError(
            "模擬交易還不支援 llm_reviews：預先錄好的審查只涵蓋歷史期間，"
            "沒有之後才成立的 Setup。LLM_HYBRID 目前只能用在回測"
        )
    if len(spec.ai_filters) > MAX_PAPER_AI_FILTERS:
        raise ValueError(
            f"模擬交易一次只能使用一個模型（ai_filters 最多 {MAX_PAPER_AI_FILTERS} 個）；"
            "要比較多個模型請用回測"
        )
    return spec


def strategy_dict(spec: BacktestSpec) -> dict[str, Any]:
    """可以存成 JSON 的完整策略設定（含補上的預設值與各模組版本），不含時間範圍。"""
    return {key: value for key, value in spec.to_dict().items() if key not in RANGE_KEYS}


def strategy_fingerprint(spec: BacktestSpec) -> str:
    """策略設定（含各模組版本）的雜湊：識別碼相同，代表設定完全相同。與時間範圍無關。"""
    canonical = json.dumps(strategy_dict(spec), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:FINGERPRINT_LENGTH]


def session_spec(strategy: Mapping[str, Any], *, start: datetime, end: datetime) -> BacktestSpec:
    """策略設定加上實際的時間範圍。

    先前儲存的設定帶著當時的版本；與目前的程式不同時丟出 `ValueError`——
    換了版本的引擎重算出來的歷史可能不一樣，不能接著原本的帳戶繼續。
    """
    return spec_from_dict({**strategy, "start": start.isoformat(), "end": end.isoformat()})
