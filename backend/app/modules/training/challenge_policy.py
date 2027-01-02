"""新舊模型比較的標準。獨立一個檔案：API 也會用到，不需要載入訓練用的套件。"""

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from app.modules.training.gates import MIN_TEST_SAMPLES


@dataclass(frozen=True, slots=True)
class ChallengePolicy:
    """比較的標準。建立比較時就存下來，看到結果之後不能改。"""

    min_new_samples: int = MIN_TEST_SAMPLES
    min_new_days: int = 30
    """重新訓練時，資料至少要比原本的多幾天；太短的話兩個模型幾乎一樣。"""
    max_selection_loss_r: float = 0.05
    """挑出來的平均淨 R 最多可以比衛冕者低多少。完全不准低的話，預測明顯較準的模型
    也會因為幾筆交易的雜訊被擋下；這個數字在第一次真正的比較之前就定好。"""

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ChallengePolicy":
        return cls(
            min_new_samples=int(data["min_new_samples"]),
            min_new_days=int(data["min_new_days"]),
            max_selection_loss_r=float(data["max_selection_loss_r"]),
        )


POLICY = ChallengePolicy()
