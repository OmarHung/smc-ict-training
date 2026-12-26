"""Setup 模型的註冊表：定義檔的 `model` 名稱 → 模型類別。

新增一個模型：寫一個 `SetupModel` 的子類別（獨立的檔案與測試），再加進 `_MODELS`。
"""

from app.modules.setups.definition import GENERIC_CONDITIONS, SetupDefinition
from app.modules.setups.models.base import SetupModel
from app.modules.setups.models.breaker_retest import BreakerRetest
from app.modules.setups.models.displacement_bos import DisplacementBos
from app.modules.setups.models.judas_swing import JudasSwing
from app.modules.setups.models.order_block_retest import OrderBlockRetest
from app.modules.setups.models.ote_entry import OteEntry
from app.modules.setups.models.silver_bullet import SilverBullet
from app.modules.setups.models.sweep_mss_fvg import SweepMssFvg

_MODELS: dict[str, type[SetupModel]] = {
    model.name: model
    for model in (
        SweepMssFvg,
        OrderBlockRetest,
        BreakerRetest,
        OteEntry,
        SilverBullet,
        JudasSwing,
        DisplacementBos,
    )
}


def model_names() -> tuple[str, ...]:
    return tuple(sorted(_MODELS))


def model_class(name: str) -> type[SetupModel]:
    try:
        return _MODELS[name]
    except KeyError:
        supported = ", ".join(model_names())
        raise ValueError(f"未知的 Setup 模型：{name}（支援：{supported}）") from None


def available_conditions(model: str) -> frozenset[str]:
    """這個模型可以使用的全部條件：通用條件加上它自己提供的。"""
    return GENERIC_CONDITIONS | model_class(model).conditions


def validate_for_model(definition: SetupDefinition) -> None:
    """定義裡的條件、停利方式與參數，是否都是這個模型支援的。"""
    model = model_class(definition.model)
    known = available_conditions(definition.model)
    unknown = sorted(name for name in definition.all_conditions if name not in known)
    if unknown:
        raise ValueError(
            f"模型 {definition.model} 不支援的條件：{', '.join(unknown)}"
            f"（可用：{', '.join(sorted(known))}）"
        )
    if definition.take_profit.mode == "structure" and not model.has_structure_target:
        raise ValueError(f"模型 {definition.model} 沒有結構目標，take_profit.mode 不能是 structure")
    model.parse_params(definition.params)


def create_model(definition: SetupDefinition) -> SetupModel:
    validate_for_model(definition)
    return model_class(definition.model)(definition)
