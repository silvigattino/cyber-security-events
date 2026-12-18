"""Step 9: the worker. Watches the landing folder and processes each day when it is complete.

Every few seconds it looks for a marker dayNN.done (written by replay.py, or by the real log
collector in a company). When day NN is the next one after the memory, it:
    1. reads the day's files (dayNN_HHMM.csv.gz) and cleans / aggregates the events
    2. computes the features with the memory of the previous days
    3. scores users and source computers with the current model
    4. in ONE transaction writes to SQL Server: the day's activity (stage), its features (feat),
       the scores (ml) and the new pairs for the memory (mem.usp_AddDay)
    5. deletes the day's files: from then on, the day lives only in the tables
    6. measures the data drift against the training days (scripts/drift.py), in ml.Drift
    7. emails the day's alerts (scripts/notify.py), logged in ml.Notifications
If anything fails, the transaction is rolled back and the files stay, so nothing is half done.

Usage (from the project root):
    python scripts/worker.py            # keep watching (Ctrl+C to stop)
    python scripts/worker.py --once     # process what is ready and exit
"""
import argparse
import re
import sys
import time
from contextlib import closing
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA, MODELS
from intrusos.db import connect
from intrusos.detector import Detector
from intrusos.ingest import aggregate_uds, clean_events, user_day_metrics
from intrusos.sqlstore import SqlFeatureStore, _append, last_day_in_db
from drift import drift_day
from notify import notify_day

INCOMING = DATA / "stream" / "incoming"
DONE = re.compile(r"day(\d+)\.done$")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def ready_days(folder: Path) -> list[int]:
    return sorted(int(m.group(1)) for p in folder.glob("day*.done") if (m := DONE.match(p.name)))


def write_results(conn, day: int, det: Detector, users: pd.DataFrame, computers: pd.DataFrame,
                  events: pd.DataFrame, seconds: float) -> None:
    u = users.assign(day=day)[["day", "rank_in_day", "user", "score", "user_pct", "worst_src",
                               "src_pct", "combined", "user_alert"]]
    c = computers.assign(day=day)[["day", "rank_in_day", "src_comp", "score", "src_alert",
                                   "n_users_ntlm", "n_new_users_ntlm", "n_new_dst_ntlm"]]
    run = pd.DataFrame([{
        "day": day, "model_version": det.meta["version"], "access_attempts": len(events),
        "users": int(events["user"].nunique()), "computers": len(c),
        "user_alerts": int(u["user_alert"].sum()), "computer_alerts": int(c["src_alert"].sum()),
        "seconds": round(seconds, 1),
    }])
    _append(conn, u, "ml.UserScores")
    _append(conn, c, "ml.ComputerScores")
    _append(conn, run, "ml.Runs")


def process_day(day: int, folder: Path, conn, det: Detector, keep_files: bool = False) -> dict:
    t0 = time.time()
    files = sorted(folder.glob(f"day{day:02d}_*.csv.gz"))
    raw = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    events = clean_events(raw)
    if set(events["day"].unique()) != {day}:
        raise ValueError(f"Files of day {day} contain other days: {sorted(events['day'].unique())}")
    uds, udm = aggregate_uds(events), user_day_metrics(events)

    store = SqlFeatureStore(conn)                     # fresh memory, straight from SQL
    fu, fs = store.features_for_day(uds, udm, day)
    users, computers = det.score(fu, fs, uds)
    seconds = time.time() - t0

    try:                                              # all or nothing
        store.save_day(day, uds, udm, fu, fs)
        write_results(conn, day, det, users, computers, events, seconds)
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    if not keep_files:
        for f in files:
            f.unlink()
        (folder / f"day{day:02d}.done").unlink()
    top = computers.iloc[0]
    return {"files": len(files), "events": len(raw), "users": int(events["user"].nunique()),
            "user_alerts": int(users["user_alert"].sum()), "computer_alerts": int(computers["src_alert"].sum()),
            "top_computer": top["src_comp"], "seconds": time.time() - t0}


def run_round(folder: Path, det: Detector, keep_files: bool, seen: dict) -> None:
    """One look at the folder: process every day that is ready, in order."""
    if not ready_days(folder):                        # nothing to do: don't even touch the database
        return
    with closing(connect()) as conn:                  # a fresh connection on every round with work
        last_day = last_day_in_db(conn)
        for day in ready_days(folder):
            if day <= last_day:
                if seen.get(day) != "skipped":
                    seen[day] = "skipped"
                    log(f"Day {day} is already in the database (memory until day {last_day}): skipped. "
                        f"Delete its files, or EXEC dbo.usp_DeleteFromDay to reprocess it.")
                continue
            if day != last_day + 1:
                if seen.get(day) != "waiting":
                    seen[day] = "waiting"
                    log(f"Day {day} is ready, but day {last_day + 1} is missing: waiting for it.")
                return
            log(f"Processing day {day}...")
            r = process_day(day, folder, conn, det, keep_files)
            log(f"Day {day} done in {r['seconds']:.0f}s: {r['events']:,} events from {r['files']} files, "
                f"{r['users']:,} users, {r['user_alerts']} user alerts, {r['computer_alerts']} computer "
                f"alerts. Top computer: {r['top_computer']}")
            last_day = day
            drift_day(conn, day)                      # step 12: data drift vs the training days
            notify_day(conn, day)                     # step 10: email the alerts (never stops the worker)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--incoming", default=str(INCOMING))
    parser.add_argument("--interval", type=float, default=10, help="seconds between checks")
    parser.add_argument("--once", action="store_true", help="process what is ready and exit")
    parser.add_argument("--keep-files", action="store_true", help="do not delete the processed files")
    args = parser.parse_args()

    folder = Path(args.incoming)
    folder.mkdir(parents=True, exist_ok=True)
    det = Detector.latest()
    log(f"Worker started. Model {det.meta['version']}, watching {folder}")
    seen = {}
    while True:
        # A nightly retrain writes a new models/latest.txt: pick it up without restarting
        if (MODELS / "latest.txt").read_text().strip() != det.meta["version"]:
            det = Detector.latest()
            log(f"New model loaded: {det.meta['version']}")
        run_round(folder, det, args.keep_files, seen)
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Worker stopped.")
