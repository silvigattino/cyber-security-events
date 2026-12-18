"""Step 3b: train both Isolation Forests on everything in the feature store and save a new
model version in models/<date>_day<N>/. This is what runs every night in production.

Usage (from the project root):  python scripts/train.py
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import IFOREST_PARAMS, MODELS, SRC_FEATURES, USER_FEATURES
from intrusos.model import train
from intrusos.store import FeatureStore

store = FeatureStore()
if store.last_day == 0:
    sys.exit("The feature store is empty: run scripts/build_store.py first.")

t0 = time.time()
# Same training filters as the notebook: rows with some history of their own
train_user = store.user[store.user["n_hist_days"] > 0].sort_values(["user", "day"])
train_src = store.src[store.src["src_age_days"] > 0]
m_user = train(train_user, USER_FEATURES, store.last_day)
m_src = train(train_src, SRC_FEATURES, store.last_day)

version = f"{datetime.now():%Y-%m-%d_%H%M}_day{store.last_day}"
out = MODELS / version
m_user.save(out / "user_model.joblib")
m_src.save(out / "src_model.joblib")
# Reference for the historical percentiles: scores of all past rows under the new models
np.savez_compressed(out / "score_ref.npz", user=m_user.score(store.user), src=m_src.score(store.src))
meta = {
    "version": version,
    "trained_until_day": store.last_day,
    "train_rows_user": len(train_user),
    "train_rows_src": len(train_src),
    "threshold_user": m_user.threshold,
    "threshold_src": m_src.threshold,
    "user_features": USER_FEATURES,
    "src_features": SRC_FEATURES,
    "iforest_params": IFOREST_PARAMS,
    "created_at": datetime.now().isoformat(timespec="seconds"),
}
(out / "meta.json").write_text(json.dumps(meta, indent=2))
(MODELS / "latest.txt").write_text(version)
print(f"Saved {out} ({time.time() - t0:.0f}s)")
print(json.dumps({k: meta[k] for k in ["trained_until_day", "train_rows_user", "train_rows_src",
                                       "threshold_user", "threshold_src"]}, indent=2))