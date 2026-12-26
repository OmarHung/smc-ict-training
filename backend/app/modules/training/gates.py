"""啟用門檻：一個模型要通過哪些檢查，才可以被設為使用中的模型。

啟用永遠是人為的動作（管理員呼叫 API），這裡只負責回答「可不可以」。
沒有通過的模型不能啟用，也沒有略過檢查的選項：

- **測試集夠大**：樣本太少時，「比基準好」可能只是運氣。
- **測試集上明確比基準好**：差異的信賴區間不包含 0。基準是「同一套流程但沒有特徵」，
  所以比基準好代表的是特徵有用，不是校準器剛好知道比較新的類別比例。
- **（分類）停利機率有做校準**：沒有校準的輸出不能當成勝率使用。
- **（分類）分數的方向沒有被校準反過來**：`sigmoid` 校準的斜率必須大於 0。斜率小於等於 0
  代表在驗證集上，模型給的停利分數越高、實際停利的比例並沒有越高；這樣的模型即使靠著
  「反過來用」在測試集上贏過基準，它學到的關係也已經不成立，模型解釋的方向也會是反的。
- **（分類）校準後的誤差在容許範圍內**。

通過門檻只代表模型的預測比基準準確，不代表依它交易可以獲利；那要到回測才看得出來。
門檻的數值是起點，不是統計上的保證。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.modules.training.samples import OutcomeClass
from app.modules.training.spec import CalibrationMethod, TrainingTask

MIN_TEST_SAMPLES = 200
MAX_CALIBRATION_ERROR = 0.1
"""校準後停利機率的 ECE 上限：預測的機率與實際發生的比例平均相差不超過 10 個百分點。"""

GATE_TEST_SAMPLES = "test_samples"
GATE_BEATS_BASELINE = "beats_baseline"
GATE_CALIBRATED = "calibrated"
GATE_SCORE_DIRECTION = "score_direction"
GATE_CALIBRATION_ERROR = "calibration_error"
TP_CLASS = OutcomeClass.TP.value


@dataclass(frozen=True, slots=True)
class GateCheck:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class GateResult:
    checks: tuple[GateCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failures(self) -> tuple[GateCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)

    def to_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "checks": [check.to_dict() for check in self.checks]}


def _dig(report: Mapping[str, Any], *path: str) -> Any:
    """沿著 `path` 往下取值；中途任何一層不存在就回傳 `None`。"""
    current: Any = report
    for key in path:
        if not isinstance(current, Mapping) or key not in current:
            return None
        current = current[key]
    return current


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _test_samples(report: Mapping[str, Any]) -> GateCheck:
    count = _dig(report, "sample_counts", "test")
    if not _is_number(count):
        return GateCheck(GATE_TEST_SAMPLES, False, "評估報告沒有測試集的樣本數")
    passed = count >= MIN_TEST_SAMPLES
    detail = f"測試集有 {count} 筆有成交的樣本（至少要 {MIN_TEST_SAMPLES} 筆）"
    return GateCheck(GATE_TEST_SAMPLES, passed, detail)


def _beats_baseline(report: Mapping[str, Any]) -> GateCheck:
    verdict = _dig(report, "verdict")
    if not isinstance(verdict, Mapping) or not isinstance(verdict.get("beats_baseline"), bool):
        return GateCheck(GATE_BEATS_BASELINE, False, "評估報告沒有與基準比較的結論")
    summary = verdict.get("summary")
    detail = summary if isinstance(summary, str) else "沒有說明"
    return GateCheck(GATE_BEATS_BASELINE, verdict["beats_baseline"], detail)


def _calibrated(report: Mapping[str, Any]) -> GateCheck:
    method = _dig(report, "calibration", "method")
    names = [item.value for item in CalibrationMethod if item is not CalibrationMethod.NONE]
    if method not in names:
        return GateCheck(
            GATE_CALIBRATED,
            False,
            f"模型沒有做機率校準，它的輸出不能當成勝率使用（可用的校準方式：{'、'.join(names)}）",
        )
    # 驗證集沒有停利（或全部是停利）的樣本時，停利那一類無從校準，維持模型原本的輸出
    if _dig(report, "calibration", "parameters", TP_CLASS, "kind") not in names:
        return GateCheck(
            GATE_CALIBRATED,
            False,
            "停利機率沒有經過校準（驗證集裡停利只有單一結果，無從校準），不能當成勝率使用",
        )
    return GateCheck(GATE_CALIBRATED, True, f"機率經過 {method} 校準")


def _score_direction(report: Mapping[str, Any]) -> GateCheck:
    kind = _dig(report, "calibration", "parameters", TP_CLASS, "kind")
    if kind == CalibrationMethod.ISOTONIC.value:
        return GateCheck(GATE_SCORE_DIRECTION, True, "保序校準不會把分數的方向反過來")
    slope = _dig(report, "calibration", "parameters", TP_CLASS, "slope")
    if kind != CalibrationMethod.SIGMOID.value or not _is_number(slope):
        return GateCheck(
            GATE_SCORE_DIRECTION, False, "停利機率沒有校準參數，無法確認分數的方向有沒有被反過來"
        )
    if slope > 0:
        detail = f"停利機率校準的斜率是 {slope:.3f}（大於 0）：分數越高，校準後的停利機率越高"
        return GateCheck(GATE_SCORE_DIRECTION, True, detail)
    return GateCheck(
        GATE_SCORE_DIRECTION,
        False,
        f"停利機率校準的斜率是 {slope:.3f}（必須大於 0）：在驗證集上，模型給的停利分數越高，"
        "實際停利的比例並沒有比較高",
    )


def _calibration_error(report: Mapping[str, Any]) -> GateCheck:
    error = _dig(report, "splits", "test", "calibrated", "expected_calibration_error_tp")
    if not _is_number(error):
        return GateCheck(GATE_CALIBRATION_ERROR, False, "評估報告沒有測試集校準後的誤差")
    passed = error <= MAX_CALIBRATION_ERROR
    detail = f"測試集校準後的 ECE 是 {error:.4f}（上限 {MAX_CALIBRATION_ERROR}"
    noise = _dig(report, "splits", "test", "calibrated", "calibration_noise_tp")
    if _is_number(noise):
        # 樣本少的時候，機率完全準確也會算出不小的 ECE；一起列出來才知道這個數字有多少是雜訊
        detail += f"；機率完全準確時預期約 {noise:.4f}"
    return GateCheck(GATE_CALIBRATION_ERROR, passed, detail + "）")


def evaluate_gates(report: Mapping[str, Any]) -> GateResult:
    """依評估報告判斷模型能不能啟用。報告缺少需要的內容時，對應的檢查視為沒有通過。"""
    checks = [_test_samples(report), _beats_baseline(report)]
    if _dig(report, "task") == TrainingTask.CLASSIFICATION.value:
        checks.extend([_calibrated(report), _score_direction(report), _calibration_error(report)])
    return GateResult(tuple(checks))
