"""Step 3a: build the feature store from the notebook's daily table (uds.parquet), days 1..UNTIL.

This is the "bootstrap": the history the system starts with. In production the worker keeps
adding days after this one (step 9).

Usage (from the project root):  python scripts/build_store.py --until 30
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA
from intrusos.store import STORE, FeatureStore

parser = argparse.ArgumentParser()
parser.add_argument("--until", type=int, required=True, help="last day to include (1-58)")
args = parser.parse_args()

uds = pd.read_parquet(DATA / "uds.parquet", filters=[("day", "<=", args.until)])
udm = pd.read_parquet(DATA / "user_day_metrics.parquet", filters=[("day", "<=", args.until)],
                      columns=["user", "day", "logins", "n_dst", "n_src", "ntlm_share"])

if STORE.exists():
    shutil.rmtree(STORE)                       # always rebuild from scratch
store = FeatureStore()
t0 = time.time()
for day in range(1, args.until + 1):
    store.add_day(uds[uds["day"] == day], udm[udm["day"] == day], day)
store.save()
print(f"Store with days 1-{store.last_day}: {len(store.user):,} user-days, "
      f"{len(store.src):,} source-days ({time.time() - t0:.0f}s) -> {STORE}")