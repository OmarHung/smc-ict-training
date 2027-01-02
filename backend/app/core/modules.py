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
    # 監控、警示、漂移偵測、重新訓練、新舊比較、替換與回復都已完成；替換一律由人決定
    PlatformModule("continuous_learning", "Continuous Learning & Monitoring", 8, "available"),
    # V2：知識庫、Agent 審查、回測重播、記憶與反思、題庫評估、模擬交易的旁觀都已完成
    PlatformModule("llm_agents", "LLM Agents & Hybrid Decision", 9, "available"),
    # 登記、檢驗、封存驗收與 LLM 草案都已完成；草案只登記，不會自己檢驗
    PlatformModule("research_lab", "Research Lab", 10, "available"),
)
