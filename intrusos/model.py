"""Step 2d: Isolation Forest training, alert threshold and scoring (Steps 5 and 11)."""
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from .config import ALERT_Q, IFOREST_PARAMS, THRESHOLD_SAMPLE


@dataclass
class AnomalyModel:
    """A fitted Isolation Forest plus everything needed to use it later."""
    model: IsolationForest
    features: list
    threshold: float          # alert if score >= threshold (99.5th pct of training scores)
    trained_until: int        # last day included in training
    n_train: int

    def score(self, df: pd.DataFrame) -> np.ndarray:
        """Anomaly score: higher = more anomalous (negated score_samples, as in the notebook)."""
        if len(df) == 0:
            return np.array([])
        return -self.model.score_samples(df[self.features])

    def save(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @staticmethod
    def load(path: Path) -> "AnomalyModel":
        return joblib.load(path)


def train(train_df: pd.DataFrame, features: list, trained_until: int) -> AnomalyModel:
    """Fit the Isolation Forest and set the alert threshold from training data only."""
    model = IsolationForest(**IFOREST_PARAMS).fit(train_df[features])
    sample = train_df.sample(min(len(train_df), THRESHOLD_SAMPLE), random_state=42)
    threshold = float(np.quantile(-model.score_samples(sample[features]), ALERT_Q))
    return AnomalyModel(model, list(features), threshold, trained_until, len(train_df))