"""模型檔：存了再載入是同一個模型；內容或套件版本不對就拒絕載入。"""

import numpy as np
import pytest

from app.modules.training import artifact
from app.modules.training.artifact import (
    LOAD_SENSITIVE,
    ArtifactError,
    checksum,
    deserialize,
    library_versions,
    serialize,
    version_problems,
)
from app.modules.training.classifier import TrainedClassifier, train_classifier
from app.modules.training.regressor import train_regressor
from app.modules.training.samples import TrainingData, prepare
from app.modules.training.spec import (
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)
from tests.fixtures.training import FEATURE_NAMES, make_samples, require_algorithm

pytestmark = pytest.mark.unit

PROBE = np.random.default_rng(99).normal(size=(40, len(FEATURE_NAMES)))


@pytest.fixture(scope="module")
def data() -> TrainingData:
    return prepare(make_samples(600, seed=1), FEATURE_NAMES)


@pytest.fixture(scope="module")
def model(data: TrainingData) -> TrainedClassifier:
    spec = TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)
    return train_classifier(spec, data).model


class TestRoundTrip:
    @pytest.mark.parametrize("algorithm", list(Algorithm))
    @pytest.mark.parametrize("calibration", [CalibrationMethod.SIGMOID, CalibrationMethod.ISOTONIC])
    def test_a_loaded_classifier_predicts_exactly_what_it_did_before(
        self, algorithm: Algorithm, calibration: CalibrationMethod, data: TrainingData
    ) -> None:
        require_algorithm(algorithm)
        params = {} if algorithm is Algorithm.LOGISTIC_REGRESSION else {"n_estimators": 30}
        spec = TrainingSpec(TrainingTask.CLASSIFICATION, algorithm, params, calibration)
        trained = train_classifier(spec, data).model
        payload = serialize(trained)

        loaded = deserialize(payload, checksum(payload), library_versions())

        assert np.array_equal(loaded.probabilities(PROBE), trained.probabilities(PROBE))
        assert loaded.spec == trained.spec
        assert loaded.feature_names == trained.feature_names
        assert loaded.present == trained.present

    @pytest.mark.parametrize(
        "algorithm", [Algorithm.RANDOM_FOREST, Algorithm.XGBOOST, Algorithm.LIGHTGBM]
    )
    def test_a_loaded_regressor_predicts_exactly_what_it_did_before(
        self, algorithm: Algorithm, data: TrainingData
    ) -> None:
        require_algorithm(algorithm)
        spec = TrainingSpec(
            TrainingTask.REGRESSION,
            algorithm,
            {"n_estimators": 30},
            calibration=CalibrationMethod.NONE,
            class_weight=ClassWeight.NONE,
        )
        trained = train_regressor(spec, data).model
        payload = serialize(trained)

        loaded = deserialize(payload, checksum(payload), library_versions())

        before, after = trained.predict(PROBE), loaded.predict(PROBE)
        assert all(np.array_equal(before[name], after[name]) for name in before)

    def test_serializing_twice_gives_the_same_bytes(self, model: TrainedClassifier) -> None:
        assert checksum(serialize(model)) == checksum(serialize(model))


class TestChecksum:
    def test_it_is_the_sha256_of_the_bytes(self) -> None:
        assert checksum(b"") == ("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")

    def test_changed_bytes_are_refused_before_anything_is_loaded(
        self, model: TrainedClassifier, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = serialize(model)
        tampered = payload[:-1] + bytes([payload[-1] ^ 1])
        loads: list[bytes] = []
        import joblib

        monkeypatch.setattr(joblib, "load", lambda source: loads.append(source))

        with pytest.raises(ArtifactError, match="檢查碼不符"):
            deserialize(tampered, checksum(payload), library_versions())

        assert loads == []

    def test_a_wrong_checksum_is_refused(self, model: TrainedClassifier) -> None:
        payload = serialize(model)

        with pytest.raises(ArtifactError, match="檢查碼不符"):
            deserialize(payload, "0" * 64, library_versions())


class TestVersions:
    def test_the_current_versions_include_python_and_the_model_libraries(self) -> None:
        versions = library_versions()

        assert {"python", "numpy", "scikit-learn", "joblib"} <= set(versions)
        assert all(isinstance(value, str) and value for value in versions.values())

    def test_a_package_that_is_not_installed_is_left_out(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(artifact, "LIBRARIES", ("numpy", "no-such-package-xyz"))

        assert set(library_versions()) == {"python", "numpy"}

    @pytest.mark.parametrize("name", LOAD_SENSITIVE)
    def test_a_different_version_of_anything_that_matters_is_refused(
        self, name: str, model: TrainedClassifier
    ) -> None:
        payload = serialize(model)
        recorded = {**library_versions(), name: "0.0.1"}

        with pytest.raises(ArtifactError, match=f"套件版本與訓練時不同：{name}（訓練時 0.0.1"):
            deserialize(payload, checksum(payload), recorded)

    def test_a_different_shap_version_does_not_block_loading(
        self, model: TrainedClassifier
    ) -> None:
        payload = serialize(model)
        recorded = {**library_versions(), "shap": "0.0.1"}

        loaded = deserialize(payload, checksum(payload), recorded)

        assert np.array_equal(loaded.probabilities(PROBE), model.probabilities(PROBE))

    def test_a_model_without_recorded_versions_is_refused(self, model: TrainedClassifier) -> None:
        payload = serialize(model)

        with pytest.raises(ArtifactError, match="沒有記錄訓練時的套件版本"):
            deserialize(payload, checksum(payload), {})

    def test_a_library_missing_now_is_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        recorded = library_versions()
        monkeypatch.setattr(artifact, "LIBRARIES", ("numpy",))

        problems = version_problems(recorded)

        assert any(problem.startswith("scikit-learn（訓練時") for problem in problems)
        assert all("目前 沒有安裝" in problem for problem in problems)

    def test_the_same_environment_has_no_problems(self) -> None:
        assert version_problems(library_versions()) == []


class TestSizeLimit:
    def test_a_model_file_over_the_limit_is_refused(
        self, model: TrainedClassifier, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(artifact, "MAX_ARTIFACT_BYTES", 100)

        with pytest.raises(ArtifactError, match="超過上限 100"):
            serialize(model)
