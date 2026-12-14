"""Step 3: load the latest trained version and score a day. Used by the API and the worker.

A model version lives in models/<version>/:
    user_model.joblib   Isolation Forest user-day + threshold
    src_model.joblib    Isolation Forest source-day + threshold
    score_ref.npz       training scores, reference for the historical percentiles
    meta.json           training day, row counts, thresholds
and models/latest.txt names the version in use.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .combine import combine
from .config import MODELS
from .model import AnomalyModel


class Detector:
    def __init__(self, version_dir: Path):
        self.dir = Path(version_dir)
        self.user_model = AnomalyModel.load(self.dir / "user_model.joblib")
        self.src_model = AnomalyModel.load(self.dir / "src_model.joblib")
        ref = np.load(self.dir / "score_ref.npz")
        self.user_ref, self.src_ref = ref["user"], ref["src"]
        self.meta = json.loads((self.dir / "meta.json").read_text())

    @classmethod
    def latest(cls, models_dir: Path = MODELS) -> "Detector":
        version = (Path(models_dir) / "latest.txt").read_text().strip()
        return cls(Path(models_dir) / version)

    def score(self, feat_user: pd.DataFrame, feat_src: pd.DataFrame, uds_day: pd.DataFrame,
              rule: str = "max"):
        """Return (ranked user-days, ranked source computers) for one day of features."""
        fu = feat_user.copy()
        fs = feat_src.copy()
        fu["score"] = self.user_model.score(fu)
        fs["score"] = self.src_model.score(fs)
        fu["user_alert"] = fu["score"] >= self.user_model.threshold
        fs["src_alert"] = fs["score"] >= self.src_model.threshold
        fs["rank_in_day"] = fs["score"].rank(ascending=False, method="min").astype(int)

        ranked = combine(fu, fs, uds_day, self.user_ref, self.src_ref, rule=rule)
        ranked = ranked.merge(fu[["user", "user_alert"]], on="user", how="left")
        return ranked, fs.sort_values("rank_in_day").reset_index(drop=True)