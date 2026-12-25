"""Setup 模型的共同介面。每個模型是獨立的外掛：自己的規則、參數、條件與測試。"""

import json
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any, ClassVar

from pydantic import TypeAdapter, ValidationError

from app.modules.setups.definition import SetupDefinition
from app.modules.setups.types import MarketContext, SetupCandidate
from app.modules.smc.config_io import describe_validation_error, reject_unknown_keys


@dataclass(frozen=True, slots=True)
class NoParams:
    """沒有專屬參數的模型。"""


@cache
def _adapter(params_type: type) -> TypeAdapter[Any]:
    return TypeAdapter(params_type)


class SetupModel(ABC):
    name: ClassVar[str]
    """模型的名稱：定義檔的 `model` 欄位。"""
    conditions: ClassVar[frozenset[str]] = frozenset()
    """這個模型另外提供的條件（通用條件之外）。"""
    has_structure_target: ClassVar[bool] = False
    """是否提供結構目標（`take_profit.mode = structure`）。"""
    params_type: ClassVar[type] = NoParams

    def __init__(self, definition: SetupDefinition) -> None:
        self.definition = definition
        self.params = self.parse_params(definition.params)

    @classmethod
    def parse_params(cls, raw: Mapping[str, Any]) -> Any:
        """把定義檔的 `params` 轉成這個模型的參數；不認得的名稱與不合規則的值都拒絕。"""
        reject_unknown_keys(cls.params_type, raw, "params")
        try:
            return _adapter(cls.params_type).validate_json(json.dumps(raw), strict=True)
        except ValidationError as exc:
            raise ValueError(describe_validation_error(exc)) from exc

    def session_names(self) -> tuple[str, ...]:
        """模型參數裡用到的時段名稱（建立引擎時會檢查它們存在於規則設定中）。"""
        return ()

    @abstractmethod
    def on_bar(self, context: MarketContext) -> list[SetupCandidate]:
        """一根 K 線收盤後呼叫一次；回傳因為這根 K 線而完成的型態。"""
