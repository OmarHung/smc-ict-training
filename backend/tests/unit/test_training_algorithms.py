"""演算法在這個環境能不能用：套件有沒有安裝、載不載得起來。"""

import importlib.util
import sys

import numpy as np
import pytest

from app.modules.training import algorithms
from app.modules.training.algorithms import (
    LINEAR_MODEL_STEP,
    NOT_CONVERGED,
    AlgorithmUnavailableError,
    build_classifier,
    build_regressor,
    fit,
    missing_package,
    unavailable_reason,
)
from app.modules.training.spec import Algorithm, CalibrationMethod, TrainingSpec, TrainingTask
from tests.fixtures.training import require_algorithm

pytestmark = pytest.mark.unit

OPTIONAL = {Algorithm.XGBOOST: "xgboost", Algorithm.LIGHTGBM: "lightgbm"}


def not_importable(monkeypatch: pytest.MonkeyPatch, package: str) -> None:
    """讓 `import package` 失敗（`sys.modules` 裡是 None 的項目會直接丟出 ImportError）。"""
    monkeypatch.setitem(sys.modules, package, None)


class TestMissingPackage:
    @pytest.mark.parametrize("algorithm", [Algorithm.LOGISTIC_REGRESSION, Algorithm.RANDOM_FOREST])
    def test_algorithms_built_on_scikit_learn_need_nothing_extra(
        self, algorithm: Algorithm
    ) -> None:
        assert missing_package(algorithm) is None

    @pytest.mark.parametrize("algorithm", list(OPTIONAL))
    def test_installed_package_is_not_reported(self, algorithm: Algorithm) -> None:
        if importlib.util.find_spec(OPTIONAL[algorithm]) is None:
            pytest.skip(f"{OPTIONAL[algorithm]} 沒有安裝")

        assert missing_package(algorithm) is None

    @pytest.mark.parametrize("algorithm", list(OPTIONAL))
    def test_package_that_is_not_installed_is_named(
        self, algorithm: Algorithm, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(algorithms.importlib.util, "find_spec", lambda name: None)

        assert missing_package(algorithm) == OPTIONAL[algorithm]

    @pytest.mark.parametrize("algorithm", list(OPTIONAL))
    def test_checking_does_not_load_the_package(
        self, algorithm: Algorithm, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """套件載不起來（例如缺少系統函式庫）時，這個檢查仍然只回答「有沒有安裝」。"""
        if importlib.util.find_spec(OPTIONAL[algorithm]) is None:
            pytest.skip(f"{OPTIONAL[algorithm]} 沒有安裝")
        seen: list[str] = []
        real = importlib.util.find_spec

        def recording(name: str) -> object:
            seen.append(name)
            return real(name)

        monkeypatch.setattr(algorithms.importlib.util, "find_spec", recording)

        assert missing_package(algorithm) is None
        assert seen == [OPTIONAL[algorithm]]


class TestUnavailableReason:
    @pytest.mark.parametrize("algorithm", [Algorithm.LOGISTIC_REGRESSION, Algorithm.RANDOM_FOREST])
    def test_algorithms_built_on_scikit_learn_are_always_available(
        self, algorithm: Algorithm
    ) -> None:
        assert unavailable_reason(algorithm) is None

    @pytest.mark.parametrize("algorithm", list(OPTIONAL))
    def test_package_that_loads_is_available(self, algorithm: Algorithm) -> None:
        require_algorithm(algorithm)

        assert unavailable_reason(algorithm) is None

    def test_lightgbm_that_cannot_load_says_how_to_fix_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        not_importable(monkeypatch, "lightgbm")

        reason = unavailable_reason(Algorithm.LIGHTGBM)

        assert reason is not None
        assert "LightGBM 無法載入" in reason and "libomp" in reason

    def test_xgboost_that_cannot_load_is_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        not_importable(monkeypatch, "xgboost")

        assert unavailable_reason(Algorithm.XGBOOST) == "XGBoost 無法載入"


class TestBuilding:
    @pytest.mark.parametrize("algorithm", list(OPTIONAL))
    def test_building_a_classifier_whose_package_cannot_load_is_refused(
        self, algorithm: Algorithm, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        not_importable(monkeypatch, OPTIONAL[algorithm])
        spec = TrainingSpec(TrainingTask.CLASSIFICATION, algorithm)

        with pytest.raises(AlgorithmUnavailableError, match="無法載入"):
            build_classifier(spec)

    @pytest.mark.parametrize("algorithm", list(OPTIONAL))
    def test_building_a_regressor_whose_package_cannot_load_is_refused(
        self, algorithm: Algorithm, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        not_importable(monkeypatch, OPTIONAL[algorithm])
        spec = TrainingSpec(TrainingTask.REGRESSION, algorithm, calibration=CalibrationMethod.NONE)

        with pytest.raises(AlgorithmUnavailableError, match="無法載入"):
            build_regressor(spec)


class TestFit:
    """訓練過程中的問題要回報給呼叫端，不可以只印在日誌裡。"""

    def _data(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        rng = np.random.default_rng(0)
        features = rng.normal(size=(300, 4))
        target = (features[:, 0] + rng.normal(size=300) > 0).astype(int)
        return features, target, np.ones(300)

    def test_an_optimiser_that_stops_before_converging_is_reported(self) -> None:
        estimator = build_classifier(
            TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)
        )
        estimator.set_params(**{f"{LINEAR_MODEL_STEP}__max_iter": 1})

        problems = fit(estimator, *self._data())

        assert problems == (NOT_CONVERGED,)
        assert "沒有收斂" in NOT_CONVERGED

    def test_a_model_that_converges_reports_nothing(self) -> None:
        estimator = build_classifier(
            TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)
        )

        assert fit(estimator, *self._data()) == ()
