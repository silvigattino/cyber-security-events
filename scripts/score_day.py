"""Step 3c / 4: load the latest model version and score the day after the store's last day.

Two input modes:
  python scripts/score_day.py                                     daily table (uds.parquet)
  python scripts/score_day.py --events samples/day09_sample.csv.gz raw events, as the API will receive them
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA
from intrusos.detector import Detector
from intrusos.ingest import aggregate_uds, clean_events, user_day_metrics
from intrusos.store import FeatureStore

parser = argparse.ArgumentParser()
parser.add_argument("--events", help="CSV with raw LANL events of one day")
args = parser.parse_args()

store = FeatureStore()
det = Detector.latest()
day = store.last_day + 1

if args.events:
    events = clean_events(pd.read_csv(args.events))
    events = events[events["day"] == day]
    uds_day, udm_day = aggregate_uds(events), user_day_metrics(events)
    print(f"Raw events: {len(events):,} access attempts of {events['user'].nunique()} users")
else:
    uds_day = pd.read_parquet(DATA / "uds.parquet", filters=[("day", "==", day)])
    udm_day = pd.read_parquet(DATA / "user_day_metrics.parquet", filters=[("day", "==", day)],
                              columns=["user", "day", "logins", "n_dst", "n_src", "ntlm_share"])

fu, fs = store.features_for_day(uds_day, udm_day, day)
users, computers = det.score(fu, fs, uds_day)
print(f"Model {det.meta['version']} scoring day {day}\n")
print("Top 10 source computers:")
print(computers.head(10)[["rank_in_day", "src_comp", "score", "src_alert", "n_users_ntlm",
                          "n_new_users_ntlm"]].to_string(index=False))
print("\nTop 10 user-days (combined, max rule):")
print(users.head(10)[["rank_in_day", "user", "user_pct", "src_pct", "worst_src",
                      "user_alert"]].round(4).to_string(index=False))