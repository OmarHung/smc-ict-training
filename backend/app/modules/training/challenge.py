"""挑戰者比較：新模型（挑戰者）有沒有比原本的模型（衛冕者）好到可以替換它。

只在**兩個模型都沒有看過**的樣本上比較：挑戰者的測試段裡、衛冕者的資料集結束之後才成立的
Setup。衛冕者自己的測試段不能用——當初就是因為它在那一段表現好才被選上的。

三項檢查全部通過才可以替換：
- 新樣本夠多；
- 挑戰者的預測明確比較準（同一批樣本的損失差，95% 區間不包含 0）；
- 依分數挑出前 20%，實際的平均淨 R 沒有明顯比衛冕者挑出來的低。

通過只代表在這段新行情上預測得比較準，不代表依它交易可以獲利。
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

import numpy as np

from app.modules.training.challenge_policy import ChallengePolicy
from app.modules.training.classifier import TrainedClassifier
from app.modules.training.gates import GateCheck, GateResult
from app.modules.training.metrics import TP_INDEX, improvement, per_sample_log_loss
from app.modules.training.ranking import selection_report
from app.modules.training.regressor import TrainedRegressor
from app.modules.training.samples import PRIMARY_TARGET, SplitData

GATE_NEW_SAMPLES = "new_samples"
GATE_BEATS_CHAMPION = "beats_champion"
GATE_SELECTION = "selection_not_worse"

type Predictor = TrainedClassifier | TrainedRegressor


def newer_than(split: SplitData, moment: datetime) -> SplitData:
    """`moment` 之後（含）才成立的樣本。"""
    keep = np.array([sample.detected_at >= moment for sample in split.samples], dtype=bool)
    samples = tuple(sample for sample, kept in zip(split.samples, keep, strict=True) if kept)
    return SplitData(samples, split.features[keep], split.weights[keep])


def _score(model: Predictor, split: SplitData) -> tuple[np.ndarray, np.ndarray]:
    """（每筆樣本的損失, 排序用的分數）。損失的種類和啟用檢查用的相同。"""
    if isinstance(model, TrainedClassifier):
        probabilities = model.probabilities(split.features)
        return per_sample_log_loss(split.classes, probabilities), probabilities[:, TP_INDEX]
    predicted = model.predict(split.features)[PRIMARY_TARGET]
    return (predicted - split.target(PRIMARY_TARGET)) ** 2, predicted


def _selected_r(selection: Mapping[str, Any]) -> float | None:
    selected = selection["selected"]
    return None if selected is None else float(selected["mean"])


def _loss_check(change: Mapping[str, Any]) -> GateCheck:
    detail = (
        f"挑戰者的損失比衛冕者小 {change['mean']:+.4f}"
        f"（95% 區間 {change['low']:+.4f} ～ {change['high']:+.4f}，整個區間要大於 0）"
    )
    return GateCheck(GATE_BEATS_CHAMPION, bool(change["is_better"]), detail)


def _selection_check(
    champion: float | None, challenger: float | None, policy: ChallengePolicy
) -> GateCheck:
    if champion is None or challenger is None:
        detail = "挑出來的樣本太少或分數全部相同，無法比較"
        return GateCheck(GATE_SELECTION, False, detail)
    detail = (
        f"各自挑出分數最高的 20%：挑戰者平均 {challenger:+.3f}R，衛冕者平均 {champion:+.3f}R"
        f"（最多可以低 {policy.max_selection_loss_r:g}R）"
    )
    return GateCheck(GATE_SELECTION, challenger >= champion - policy.max_selection_loss_r, detail)


def _samples_check(count: int, policy: ChallengePolicy) -> GateCheck:
    detail = f"兩個模型都沒看過的樣本有 {count} 筆（至少要 {policy.min_new_samples} 筆）"
    return GateCheck(GATE_NEW_SAMPLES, count >= policy.min_new_samples, detail)


def compare(
    champion: Predictor,
    challenger: Predictor,
    *,
    champion_data: SplitData,
    challenger_data: SplitData,
    policy: ChallengePolicy,
) -> dict[str, Any]:
    """比較的報告；`passed` 是能不能替換。

    兩份資料是同一批樣本，只差在特徵的欄位順序（各自照模型訓練時的順序）。
    樣本不足時只列出筆數，不計算任何分數：先看到結果就等於偷看了之後要用來判斷的資料。
    """
    enough = _samples_check(len(challenger_data), policy)
    if not enough.passed:
        return {**GateResult((enough,)).to_dict(), "samples": len(challenger_data), "models": None}
    champion_loss, champion_score = _score(champion, champion_data)
    challenger_loss, challenger_score = _score(challenger, challenger_data)
    realized = challenger_data.target(PRIMARY_TARGET)
    selections = [selection_report(score, realized) for score in (champion_score, challenger_score)]
    change = improvement(champion_loss, challenger_loss)
    before, after = (_selected_r(item) for item in selections)
    checks = GateResult((enough, _loss_check(change), _selection_check(before, after, policy)))
    return {
        **checks.to_dict(),
        "samples": len(challenger_data),
        "first_at": challenger_data.samples[0].detected_at.isoformat(),
        "last_at": challenger_data.samples[-1].detected_at.isoformat(),
        "improvement": change,
        "models": {
            "champion": {"loss": float(champion_loss.mean()), "selected_r": before},
            "challenger": {"loss": float(challenger_loss.mean()), "selected_r": after},
        },
    }
