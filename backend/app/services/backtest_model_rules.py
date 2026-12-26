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
from datetime import datetime, timedelta
from typing import Any

from app.models import DatasetVersion, ModelRecord
from app.modules.backtesting.config import (
    AiFilter,
    BacktestSpec,
    EntryOrderType,
    current_versions,
)
from app.modules.datasets.recipe import MAX_EMBARGO_HOURS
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


def _embargo(recipe: Mapping[str, Any]) -> timedelta | None:
    """資料集切開各段時留的間隔；配方裡讀不出來（或不是配方會接受的值）時是 None。"""
    split = recipe.get("split")
    hours = split.get("embargo_hours") if isinstance(split, dict) else None
    is_number = isinstance(hours, int | float) and not isinstance(hours, bool)
    if not is_number or not 0 <= hours <= MAX_EMBARGO_HOURS:  # NaN 兩個比較都不成立
        return None
    return timedelta(hours=hours)


def longest_trade(spec: BacktestSpec) -> timedelta:
    """一個 Setup 從成立到出場最久要多久——成立當下就知道的上限，與之後的價格無關。

    進場單最晚在成立之後 `max_age_bars` 根失效（`modules/setups/plan.py` 的 `_expiry`），成交之後
    最多再持有 `max_holding_bars` 根（`modules/backtesting/broker.py` 的 `holding_deadline`）；
    成交與出場都可能落在那一根的中間，所以各多算一根。取所有定義裡最長的。
    """
    holding = spec.execution.max_holding_bars
    return max(
        definition.timeframe.delta * (definition.max_age_bars + holding + 2)
        for definition in spec.definitions
    )


def in_sample_from(version: DatasetVersion, spec: BacktestSpec) -> datetime | None:
    """模型看過的期間從什麼時候開始：在這個時刻之前**成立**的 Setup，模型沒有看過。

    資料集只收成立在 `range_start` 之後的 Setup，所以更早的交易不在訓練資料裡；但它的結果
    不可以與最早的訓練樣本重疊。這裡用的是資料集切開訓練、驗證、測試時同一條規則
    （`modules/datasets/splits.py`）：較早那一段的結果，要在下一段開始前至少一個 embargo 就
    已經知道，也就是 `range_start` 減掉 embargo 之前。

    - 回測在那之前就結束：`end` 時部位會強制平倉，每一筆交易都符合，界線就是那個時刻。
    - 回測跑進訓練資料的期間：界線再往前留 `longest_trade`。**不看交易實際在什麼時候出場**
      ——那是成立當下還不知道的事，照它分類會把「出場得快的」挑進證據裡。

    不知道要留多少間隔、資料集沒有可用的時間切分，或這個時刻沒有比測試段的起點早（紀錄互相
    矛盾）時是 None：訓練資料之前的期間一律當作看過。
    """
    cutoff = out_of_sample_from(version)
    embargo = _embargo(version.recipe or {})
    if cutoff is None or embargo is None:
        return None
    known_by = version.range_start - embargo
    start = known_by if spec.end <= known_by else known_by - longest_trade(spec)
    return start if start < cutoff else None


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


def _period_note(
    name: str,
    spec: BacktestSpec,
    version: DatasetVersion,
    cutoff: datetime | None,
    since: datetime | None,
) -> str | None:
    """回測範圍與模型看過的期間（`since` ～ `cutoff`）的關係，需要提醒的事。"""
    if cutoff is None:
        return None
    starts_earlier = since is not None and spec.start < since
    if spec.end <= cutoff and not starts_earlier:
        return (
            f"整個回測範圍都在 {name} 的訓練與校準期間之內（測試段從 {cutoff.isoformat()} "
            "開始）：這次回測沒有樣本外的期間。"
        )
    if spec.end > cutoff and spec.start < version.range_end:
        earlier = f"{since.isoformat()} 之前與 " if since is not None and starts_earlier else ""
        return (
            f"{name} 的測試段（{cutoff.isoformat()} ～ {version.range_end.isoformat()}）"
            "已經被用來評估模型、決定它有沒有通過門檻；"
            f"完全沒有被用過的資料是 {earlier}{version.range_end.isoformat()} 之後的期間。"
        )
    return None


def model_warnings(
    spec: BacktestSpec,
    model: ModelRecord,
    version: DatasetVersion,
    cutoff: datetime | None,
    since: datetime | None,
) -> tuple[str, ...]:
    """模型可以用，但解讀結果時要知道的事。

    `cutoff`、`since`：模型看過的期間的結尾與開頭（`out_of_sample_from`、`in_sample_from`）。
    """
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
    period = _period_note(name, spec, version, cutoff, since)
    if period is not None:
        notes.append(period)
    return tuple(notes)
