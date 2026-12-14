"""Step 3: the feature store, i.e. everything the system remembers between runs.

    data/store/
      history/              the History tables (pairs already seen, running sums)
      features_user.parquet user-day feature rows of all processed days (training data)
      features_src.parquet  source-day feature rows of all processed days (training data)

The worker (step 9) adds one day at a time with `add_day`; train.py reads it every night.
"""
from pathlib import Path

import pandas as pd

from .config import DATA
from .features import History, src_day_features, user_day_features

STORE = DATA / "store"


class FeatureStore:
    def __init__(self, folder: Path = STORE):
        self.folder = Path(folder)
        if (self.folder / "history").exists():
            self.history = History.load(self.folder / "history")
            self.user = pd.read_parquet(self.folder / "features_user.parquet")
            self.src = pd.read_parquet(self.folder / "features_src.parquet")
        else:
            self.history, self.user, self.src = History(), pd.DataFrame(), pd.DataFrame()

    @property
    def last_day(self) -> int:
        return self.history.last_day

    def features_for_day(self, uds_day: pd.DataFrame, udm_day: pd.DataFrame, day: int):
        """Features of one day computed with the memory of previous days (does not change the store)."""
        if day <= self.last_day:
            raise ValueError(f"Day {day} is already in the store (last day {self.last_day})")
        fu = user_day_features(uds_day, udm_day, self.history).assign(day=day)
        fs = src_day_features(uds_day, self.history, day).assign(day=day)
        return fu, fs

    def add_day(self, uds_day: pd.DataFrame, udm_day: pd.DataFrame, day: int) -> None:
        """Compute the day's features, append them and update the memory."""
        fu, fs = self.features_for_day(uds_day, udm_day, day)
        self.user = pd.concat([self.user, fu], ignore_index=True)
        self.src = pd.concat([self.src, fs], ignore_index=True)
        self.history.update(uds_day, udm_day, day)

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.history.save(self.folder / "history")
        self.user.to_parquet(self.folder / "features_user.parquet", index=False)
        self.src.to_parquet(self.folder / "features_src.parquet", index=False)