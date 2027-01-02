"""模型替換的查詢：哪一次比較允許替換、回復要回到哪一個模型。"""

import uuid

from sqlalchemy import Select, select

from app.models import ModelActivation, ModelChallenge

ACTIVATE, ROLLBACK, DEACTIVATE = "activate", "rollback", "deactivate"


def passed_challenge_stmt(champion_id: uuid.UUID, challenger_id: uuid.UUID) -> Select[tuple]:
    """允許用挑戰者換掉衛冕者的那一次比較。"""
    return select(ModelChallenge.id).where(
        ModelChallenge.champion_id == champion_id,
        ModelChallenge.challenger_id == challenger_id,
        ModelChallenge.passed.is_(True),
    )


def rolled_back_stmt(model_id: uuid.UUID) -> Select[tuple]:
    """這個模型曾經因為回復而被換下來的紀錄。"""
    return (
        select(ModelActivation.id)
        .where(ModelActivation.action == ROLLBACK, ModelActivation.previous_model_id == model_id)
        .limit(1)
    )


def replaced_by_stmt(model_id: uuid.UUID) -> Select[tuple]:
    """這個模型最近一次啟用時，換下來的是哪一個模型（沒有時是空值）。"""
    return (
        select(ModelActivation.previous_model_id)
        .where(ModelActivation.action == ACTIVATE, ModelActivation.model_id == model_id)
        .order_by(ModelActivation.id.desc())
        .limit(1)
    )
