"""對照用的簡單模型：Research Lab 的特徵加上 Logistic Regression，不需要 GPU。"""

import numpy as np
from numpy.typing import NDArray


def fit_predict(
    features: NDArray[np.float32], hit: NDArray[np.float32], train: NDArray[np.bool_], seed: int
) -> NDArray[np.float64]:
    """只用 `train` 配適（含補值與標準化），回傳每一筆的命中機率。"""
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    model = make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True),
        StandardScaler(),
        LogisticRegression(max_iter=1000, random_state=seed),
    )
    model.fit(features[train], hit[train].astype(int))
    result: NDArray[np.float64] = model.predict_proba(features)[:, 1]
    return result
