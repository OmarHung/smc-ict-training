"""三種決策模式。唯一的差別是規則與風險之間多了哪一道關卡；多出來的關卡只能否決。"""

from enum import StrEnum


class DecisionMode(StrEnum):
    RULE_BASED = "RULE_BASED"
    """規則 → 風險。"""
    ML_ASSISTED = "ML_ASSISTED"
    """規則 → 模型門檻 → 風險。"""
    LLM_HYBRID = "LLM_HYBRID"
    """規則 → Agent 審查 → 風險。"""
