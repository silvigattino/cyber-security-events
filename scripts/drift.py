"""Step 12: data drift monitoring.

The model learned what "normal" looks like on its training days. If the network changes (more
users, new computers, other habits), the model starts seeing everything as odd, or nothing.
For every processed day and every feature the model uses, this compares the day's values with
the training days using the PSI (Population Stability Index):
    PSI < 0.10 stable · 0.10 to 0.25 moderate · > 0.25 drift (time to think about retraining)
Results go to ml.Drift (one row per day x feature), so SSMS and the dashboard can show them.

The worker runs it after every day. It can also be run by hand:
    python scripts/drift.py --day 12      # one day
    python scripts/drift.py --all         # every processed day that has no drift yet
"""
import argparse
import json
import sys
import time
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import MODELS
from intrusos.db import connect, insert_df, read_sql

MODERATE, DRIFT = 0.10, 0.25
EPS = 1e-4                                    # empty bins would make the log blow up


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def psi(train: np.ndarray, today: np.ndarray, bins: int = 10) -> float:
    """PSI with the training deciles as bins. Repeated edges (many zeros) are merged."""
    edges = np.unique(np.quantile(train, np.linspace(0, 1, bins + 1)[1:-1]))
    edges = np.concatenate(([-np.inf], edges, [np.inf]))
    e = np.histogram(train, edges)[0] / len(train)
    a = np.histogram(today, edges)[0] / len(today)
    e, a = np.clip(e, EPS, None), np.clip(a, EPS, None)
    return float(np.sum((a - e) * np.log(a / e)))


def status(value: float) -> str:
    return "drift" if value > DRIFT else "moderate" if value > MODERATE else "stable"


# Same rows the model was trained on: entities with some history of their own (see train.py)
TABLES = {"user": ("feat.UserFeatures", "n_hist_days", "user_features"),
          "computer": ("feat.SrcFeatures", "src_age_days", "src_features")}


def compute(conn, day: int) -> pd.DataFrame:
    """One row per feature: PSI of `day` against the training days of the model that scored it."""
    run = read_sql(conn, "SELECT model_version FROM ml.Runs WHERE day = ?", (day,))
    if run.empty:
        raise ValueError(f"Day {day} is not in ml.Runs: the worker has not processed it yet")
    version = run["model_version"].iloc[0]
    meta = json.loads((MODELS / version / "meta.json").read_text())
    rows = []
    for entity, (table, history_col, key) in TABLES.items():
        cols = meta[key]
        select = ", ".join(["day"] + cols)
        train = read_sql(conn, f"SELECT {select} FROM {table} WHERE day <= ? AND {history_col} > 0",
                         (meta["trained_until_day"],))
        today = read_sql(conn, f"SELECT {select} FROM {table} WHERE day = ? AND {history_col} > 0", (day,))
        if today.empty:
            continue
        for c in cols:
            t, d = train[c].astype(float).to_numpy(), today[c].astype(float).to_numpy()
            value = psi(t, d)
            rows.append({"day": day, "model_version": version, "entity": entity, "feature": c,
                         "psi": round(value, 4), "status": status(value),
                         "mean_train": round(float(t.mean()), 4), "mean_day": round(float(d.mean()), 4)})
    return pd.DataFrame(rows)


def drift_day(conn, day: int) -> str:
    """Compute and save the drift of one day. Never raises: drift must not stop the detection."""
    try:
        done = read_sql(conn, "SELECT COUNT(*) AS n FROM ml.Drift WHERE day = ?", (day,))
        if int(done["n"].iloc[0]) > 0:
            return "already done"
        df = compute(conn, day)
        insert_df(conn, df, "ml.Drift")
        conn.commit()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log(f"Day {day}: drift FAILED: {type(e).__name__}: {e}")
        return "failed"
    n = df["status"].value_counts()
    log(f"Day {day}: drift on {n.get('drift', 0)} features, moderate on {n.get('moderate', 0)}, "
        f"stable on {n.get('stable', 0)}.")
    return "done"


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--day", type=int)
    group.add_argument("--all", action="store_true", help="every processed day without drift yet")
    args = parser.parse_args()
    with closing(connect()) as conn:
        if args.all:
            days = read_sql(conn, "SELECT day FROM ml.Runs WHERE day NOT IN (SELECT DISTINCT day FROM ml.Drift) "
                                  "ORDER BY day")["day"].astype(int).tolist()
        else:
            days = [args.day]
        if not days:
            log("Nothing to do: every processed day already has its drift.")
        for d in days:
            drift_day(conn, d)


if __name__ == "__main__":
    main()
