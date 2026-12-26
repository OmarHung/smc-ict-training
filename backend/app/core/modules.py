"""平台模組的實作狀態。

這份清單是「實際實作進度」的單一來源：API 的 `/system/info` 與前端側邊欄都讀它。
某個階段的程式碼與測試都完成之後，才可以把狀態改成 `available`。
"""

from dataclasses import dataclass
from typing import Literal

ModuleState = Literal["available", "in_progress", "planned"]


@dataclass(frozen=True, slots=True)
class PlatformModule:
    key: str
    name: str
    phase: int
    status: ModuleState


PLATFORM_MODULES: tuple[PlatformModule, ...] = (
    PlatformModule("foundation", "Project Foundation", 1, "available"),
    PlatformModule("market_data", "Market Data Engine", 2, "available"),
    PlatformModule("smc_ict_rules", "SMC / ICT Rule Engine", 3, "available"),
    PlatformModule("setup_dataset", "Setup & Dataset Engine", 4, "available"),
    PlatformModule("ml_training", "ML Training", 5, "available"),
    PlatformModule("backtesting", "Backtesting", 6, "available"),
    PlatformModule("paper_trading", "Paper Trading", 7, "available"),
    PlatformModule("continuous_learning", "Continuous Learning & Monitoring", 8, "planned"),
    # V2：知識庫、Agent 審查與回測重播已完成；記憶、反思、評估與模擬交易整合還沒有
    PlatformModule("llm_agents", "LLM Agents & Hybrid Decision", 9, "in_progress"),
)
