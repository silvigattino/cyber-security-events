"""Step 2c check: recompute every feature day by day with intrusos.features and compare
with the tables the notebook saved (features_user_day.parquet, features_src_day.parquet).

Usage (from the project root):  python scripts/validate_features.py
"""
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA, SRC_FEATURES, USER_FEATURES
from intrusos.features import History, src_day_features, user_day_features

uds = pd.read_parquet(DATA / "uds.parquet")
udm = pd.read_parquet(DATA / "user_day_metrics.parquet",
                      columns=["user", "day", "logins", "n_dst", "n_src", "ntlm_share"])
nb_user = pd.read_parquet(DATA / "features_user_day.parquet")
nb_src = pd.read_parquet(DATA / "features_src_day.parquet")

hist, user_rows, src_rows = History(), [], []
t0 = time.time()
for day in range(1, int(uds["day"].max()) + 1):
    uds_day, udm_day = uds[uds["day"] == day], udm[udm["day"] == day]
    user_rows.append(user_day_features(uds_day, udm_day, hist).assign(day=day))
    src_rows.append(src_day_features(uds_day, hist, day).assign(day=day))
    hist.update(uds_day, udm_day, day)          # only after the day is scored
print(f"Recomputed 58 days in {time.time() - t0:.0f}s\n")


def compare(ours, notebook, keys, cols, title):
    m = ours.merge(notebook, on=keys, suffixes=("", "_nb"))
    print(f"{title}: {len(ours):,} rows (notebook {len(notebook):,}, matched {len(m):,})")
    for c in cols:
        diff = (m[c] - m[f"{c}_nb"]).abs()
        status = "OK" if diff.max() < 1e-6 else f"DIFFERENT in {(diff > 1e-6).mean():.2%} of rows"
        print(f"  {c:<22} {status}")
    print()


compare(pd.concat(user_rows), nb_user, ["user", "day"], USER_FEATURES + ["n_hist_days"], "User-day")
compare(pd.concat(src_rows), nb_src, ["src_comp", "day"], SRC_FEATURES + ["src_age_days"], "Source-day")