"""Health check 與系統資訊的回應 schema。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ComponentState = Literal["ok", "down"]
OverallState = Literal["ok", "degraded", "down"]
ModuleState = Literal["available", "in_progress", "planned"]


class ComponentHealth(BaseModel):
    status: ComponentState
    detail: str
    latency_ms: float | None = None


class HealthReport(BaseModel):
    status: OverallState
    version: str
    environment: str
    timestamp: datetime
    components: dict[str, ComponentHealth]


class LivenessReport(BaseModel):
    status: Literal["ok"]
    version: str


class ModuleInfo(BaseModel):
    key: str
    name: str
    phase: int
    status: ModuleState


class SystemInfo(BaseModel):
    app_name: str
    version: str
    environment: str
    live_trading_enabled: bool
    default_exchange: str
    default_symbols: list[str]
    default_timeframes: list[str]
    modules: list[ModuleInfo]
