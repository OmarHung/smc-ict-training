"""AI 過濾的規則：一個已登錄的模型能不能用在某一次回測上。

**模型只能用在它訓練時的那一種輸入上。** 特徵是規則引擎算出來的，Setup 定義或規則設定不同，
同一個特徵名稱代表的就不是同一件事，模型的分數沒有意義。所以這裡要求：

- 規則、Setup、特徵的程式版本與訓練用的資料集相同；
- 回測的每一個 Setup 定義都出現在那個資料集的配方裡，內容完全相同；
- 回測用到的每一個時間框架的規則設定也與配方相同。

不符合就拒絕回測，而不是算出一個看起來正常的分數。

API 與 worker 都會用到這個模組（API 在建立回測時就先檢查），所以這裡不載入模型檔，
也不載入任何數值運算的套件。
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.models import DatasetVersion, ModelRecord
from app.modules.backtesting.config import (
    AiFilter,
    BacktestSpec,
    EntryOrderType,
    current_versions,
)
from app.modules.training.spec import TrainingTask

CHECKED_VERSIONS = ("rule", "setup", "feature")
MAX_LISTED = 5


class ModelFilterError(Exception):
    """這個模型不能用在這次回測上。訊息可以直接告訴使用者。"""


def model_name(model: ModelRecord) -> str:
    return f"{model.name} v{model.version}"


def _version_problem(model: ModelRecord) -> str | None:
    current = current_versions()
    trained = model.dataset_versions or {}
    changed = [
        f"{name}（訓練時 {str(trained.get(name))[:16]}，目前 {current[name]}）"
        for name in CHECKED_VERSIONS
        if trained.get(name) != current[name]
    ]
    if not changed:
        return None
    return (
        f"訓練用的資料集與目前的程式版本不同：{'、'.join(changed)}。"
        "請用目前的版本重新建置資料集並訓練"
    )


def _recipe_problem(spec: BacktestSpec, recipe: Mapping[str, Any]) -> str | None:
    trained = {
        item.get("name"): item for item in recipe.get("definitions", []) if isinstance(item, dict)
    }
    unseen = [d.name for d in spec.definitions if d.name not in trained]
    if unseen:
        return f"模型沒有用這些 Setup 定義訓練過：{'、'.join(unseen[:MAX_LISTED])}"
    changed = [d.name for d in spec.definitions if d.to_dict() != trained[d.name]]
    if changed:
        return (
            f"這些 Setup 定義的內容與模型訓練時不同：{'、'.join(changed[:MAX_LISTED])}。"
            "請使用模型的資料集配方裡的定義"
        )
    configs = recipe.get("smc_configs", {})
    different = [
        timeframe.value
        for timeframe, config in spec.smc_configs.items()
        if config.to_dict() != configs.get(timeframe.value)
    ]
    if different:
        return (
            f"這些時間框架的規則設定與模型訓練時不同：{'、'.join(different)}。"
            "請使用模型的資料集配方裡的 smc_configs"
        )
    return None


def model_problem(
    spec: BacktestSpec, item: AiFilter, model: ModelRecord, version: DatasetVersion | None
) -> str | None:
    """這個模型不能用在這次回測上的原因；可以用時是 `None`。"""
    name = model_name(model)
    is_classifier = model.task == TrainingTask.CLASSIFICATION.value
    if is_classifier and not 0.0 <= item.threshold <= 1.0:
        return (
            f"{name} 是分類模型，門檻是停利機率的下限，必須介於 0 與 1"
            f"（收到 {item.threshold:g}）"
        )
    if version is None:
        return f"找不到模型 {name} 訓練用的資料集版本，無法確認它適用的範圍"
    problem = _version_problem(model) or _recipe_problem(spec, version.recipe or {})
    return f"模型 {name} 不能用在這次回測上：{problem}" if problem else None


def out_of_sample_from(version: DatasetVersion) -> datetime | None:
    """這個時刻之後成立的 Setup，模型在訓練與校準時都沒有看過（資料集測試段的起點）。

    資料集沒有可用的時間切分，或紀錄的內容讀不出來時是 None（不知道界線在哪裡）。
    """
    splits = (version.statistics or {}).get("splits")
    if not isinstance(splits, dict) or not splits.get("available"):
        return None
    test = splits.get("test")
    start = test.get("start") if isinstance(test, dict) else None
    if not isinstance(start, str):
        return None
    try:
        moment = datetime.fromisoformat(start)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _label_differences(spec: BacktestSpec, recipe: Mapping[str, Any]) -> list[str]:
    """這次回測的進出場方式，與資料集產生標籤時的做法有哪些不同。

    標籤的做法是固定的：限價進場、一個停損、一個停利、最多持有 `max_holding_bars` 根。
    """
    label = recipe.get("label")
    settings: Mapping[str, Any] = label if isinstance(label, dict) else {}
    execution, management = spec.execution, spec.management
    differences: list[str] = []
    if execution.entry_order is not EntryOrderType.LIMIT:
        differences.append(f"進場單是 {execution.entry_order.value}（標籤是限價進場）")
    fill_rule = settings.get("fill_rule")
    if fill_rule is not None and fill_rule != execution.fill_rule:
        differences.append(f"限價單的成交規則是 {execution.fill_rule}（標籤是 {fill_rule}）")
    holding = settings.get("max_holding_bars")
    if holding is not None and holding != execution.max_holding_bars:
        differences.append(f"最多持有 {execution.max_holding_bars} 根（標籤是 {holding} 根）")
    if management.partial_targets:
        differences.append("有分批停利（標籤只有一個停利）")
    if management.break_even is not None:
        differences.append("有保本（標籤的停損不會移動）")
    if management.trailing_stop is not None:
        differences.append("有移動停損（標籤的停損不會移動）")
    return differences


def model_warnings(
    spec: BacktestSpec, model: ModelRecord, version: DatasetVersion, cutoff: datetime | None
) -> tuple[str, ...]:
    """模型可以用，但解讀結果時要知道的事。"""
    name = model_name(model)
    notes: list[str] = []
    differences = _label_differences(spec, version.recipe or {})
    if differences:
        notes.append(
            f"這次回測的進出場方式與 {name} 訓練時的標籤不同：{'；'.join(differences)}。"
            "模型的分數是在標籤的做法之下學到的，換了做法之後同一個門檻代表的意義不一樣，"
            "需要另外驗證。"
        )
    if not (model.gates or {}).get("passed"):
        notes.append(
            f"{name} 沒有通過啟用門檻：它在測試集上沒有證明自己比基準好，"
            "這份比較只能當作研究，不能當作可以使用這個模型的依據。"
        )
    untrained = [symbol for symbol in spec.symbols if symbol not in (version.symbols or [])]
    if untrained:
        notes.append(f"{name} 的訓練資料不包含 {'、'.join(untrained)}：在這些商品上是外推。")
    if cutoff is not None and spec.end <= cutoff:
        notes.append(
            f"整個回測範圍都在 {name} 的訓練與校準期間之內（測試段從 {cutoff.isoformat()} "
            "開始）：這次回測沒有樣本外的期間。"
        )
    elif cutoff is not None and spec.start < version.range_end:
        notes.append(
            f"{name} 的測試段（{cutoff.isoformat()} ～ {version.range_end.isoformat()}）"
            "已經被用來評估模型、決定它有沒有通過門檻；"
            f"完全沒有被用過的資料是 {version.range_end.isoformat()} 之後的期間。"
        )
    return tuple(notes)
