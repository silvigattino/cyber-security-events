"""Step 2d check: full walk-forward with the production package (days 3-58), evaluated with
the red team labels exactly like Step 13b of the notebook. Labels are used ONLY here.

Usage (from the project root):  python scripts/walk_forward.py
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.combine import combine
from intrusos.config import DATA, SRC_FEATURES, TOP_K_USERS, USER_FEATURES
from intrusos.features import History, src_day_features, user_day_features
from intrusos.model import train

FIRST_TEST_DAY = 3

uds = pd.read_parquet(DATA / "uds.parquet")
udm = pd.read_parquet(DATA / "user_day_metrics.parquet",
                      columns=["user", "day", "logins", "n_dst", "n_src", "ntlm_share"])
rt = pd.read_csv(DATA / "redteam.txt.gz", names=["time", "user", "src_comp", "dst_comp"])
rt["user"] = rt["user"].str.split("@").str[0]
rt["day"] = rt["time"] // 86400 + 1
attacked = set(map(tuple, rt[["user", "day"]].drop_duplicates().values))

hist = History()
past_user, past_src = [], []            # feature rows of previous days (training data)
user_ref, src_ref = np.array([]), np.array([])
results = []
t0 = time.time()
for day in range(1, int(uds["day"].max()) + 1):
    uds_day, udm_day = uds[uds["day"] == day], udm[udm["day"] == day]
    fu = user_day_features(uds_day, udm_day, hist).assign(day=day)
    fs = src_day_features(uds_day, hist, day).assign(day=day)

    if day >= FIRST_TEST_DAY:
        tu = pd.concat(past_user).sort_values(["user", "day"])
        ts = pd.concat(past_src)
        m_user = train(tu[tu["n_hist_days"] > 0], USER_FEATURES, day - 1)
        m_src = train(ts[ts["src_age_days"] > 0], SRC_FEATURES, day - 1)
        fu["score"], fs["score"] = m_user.score(fu), m_src.score(fs)
        ranked = combine(fu, fs, uds_day, user_ref, src_ref, rule="max")
        ranked["day"] = day
        ranked["user_alert"] = ranked["score"] >= m_user.threshold
        results.append(ranked)
        user_ref = np.concatenate([user_ref, fu["score"].values])
        src_ref = np.concatenate([src_ref, fs["score"].values])
        print(f"day {day:2d}  alerts {ranked['user_alert'].sum():3d}  ({time.time() - t0:.0f}s)", flush=True)

    past_user.append(fu)
    past_src.append(fs)
    hist.update(uds_day, udm_day, day)

res = pd.concat(results, ignore_index=True)
res["attacked"] = [int((u, d) in attacked) for u, d in zip(res["user"], res["day"])]
ranks = res.loc[res["attacked"] == 1, "rank_in_day"]
hit_days = res.loc[(res["attacked"] == 1) & (res["rank_in_day"] <= TOP_K_USERS), "day"].nunique()
att_days = res.loc[res["attacked"] == 1, "day"].nunique()
print("\nCombined (max), historical percentiles. Notebook Step 13b: AP 0.1899, median rank 31.5, top-100 86.1%")
print(f"  Average Precision:            {average_precision_score(res['attacked'], res['combined']):.4f}")
print(f"  Median rank of attacked:      {ranks.median():.1f}")
print(f"  Attacked user-days in top 100: {(ranks <= TOP_K_USERS).mean():.1%}")
print(f"  Attack days with a hit:        {hit_days}/{att_days}")
res.to_parquet(DATA / "scores_production_check.parquet", index=False)