"""Step 8: replay LANL events as if they were arriving live.

Reads the raw events of one day and drops them, in time order, as small files into a
"landing" folder: one file per batch of simulated minutes (default 15). The worker (step 9)
watches that folder and scores each day when it is complete.

Each file is written under a temporary name and then renamed, so the worker never reads a
half-written file. When the day ends, a marker file dayNN.done says "this day is complete".

Usage (from the project root):
    python scripts/replay.py --source samples/day09_sample.csv.gz --day 9 --speed 720
    python scripts/replay.py --source data/auth_users.parquet --day 10 --speed 0
--speed 720 means 720 simulated seconds per real second: a whole day in 2 minutes.
--speed 1 is real time: a day of data takes a real day.
--speed 0 means no waiting at all (as fast as possible).

Feeder mode (--follow): plays one day after another, forever, like a log collector would.
The next day is always the one after the last day in SQL Server (ml.Runs), so it never
repeats a day and, after a restart, picks up where it was. It waits while the worker still
has a complete day to process.
    python scripts/replay.py --source data/auth_users.parquet --follow --to-day 58 --speed 1
"""
import argparse
import os
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA, ROOT
from intrusos.ingest import RAW_COLUMNS

INCOMING = DATA / "stream" / "incoming"


def load_day(source: Path, day: int) -> pd.DataFrame:
    """Raw events of one day, LANL format, sorted by time."""
    t0, t1 = (day - 1) * 86400, day * 86400
    src = source.as_posix()
    if source.suffix == ".parquet":
        # the big parquet stores success as a boolean: back to the raw 'Success'/'Fail'
        query = f"""
            SELECT time, src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, orientation,
                   CASE WHEN success THEN 'Success' ELSE 'Fail' END AS success
            FROM read_parquet('{src}') WHERE time >= {t0} AND time < {t1} ORDER BY time
        """
    else:
        query = f"SELECT * FROM read_csv('{src}', header=true) WHERE time >= {t0} AND time < {t1} ORDER BY time"
    return duckdb.sql(query).df()[RAW_COLUMNS]


def write_atomic(df: pd.DataFrame, path: Path) -> None:
    """Write to a temporary name, then rename: readers see the whole file or nothing."""
    tmp = path.with_name(path.name + ".part")
    df.to_csv(tmp, index=False, compression="gzip")
    os.replace(tmp, path)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def replay_day(source: Path, day: int, out: Path, batch_minutes: int, speed: float, resume: bool = False) -> None:
    """Drop one day as batch files + dayNN.done. With resume, batches already in out are kept
    (a day cut halfway by a restart goes on from where it was)."""
    events = load_day(source, day)
    if events.empty:
        sys.exit(f"No events of day {day} in {source}")

    step = batch_minutes * 60
    day_start = (day - 1) * 86400
    batch = (events["time"] - day_start) // step
    log(f"Day {day}: {len(events):,} events -> {batch.nunique()} files of {batch_minutes} min in {out}")

    wait = step / speed if speed > 0 else 0
    for b in range(86400 // step):
        minute = b * batch_minutes
        name = f"day{day:02d}_{minute // 60:02d}{minute % 60:02d}.csv.gz"
        if resume and (out / name).exists():
            continue                                    # written before the restart
        chunk = events[batch == b]
        if len(chunk):
            write_atomic(chunk, out / name)
            print(f"  {name}: {len(chunk):,} events", flush=True)
        if wait:
            time.sleep(wait)

    (out / f"day{day:02d}.done").write_text(f"{len(events)}\n")
    log(f"Day {day} complete: day{day:02d}.done")


def follow(source: Path, out: Path, to_day: int, batch_minutes: int, speed: float, poll: float = 60) -> None:
    """Feeder: next day = last day in SQL + 1, one after another, until to_day."""
    from contextlib import closing
    from intrusos.db import connect
    from intrusos.sqlstore import last_day_in_db

    log(f"Feeder started: up to day {to_day}, speed {speed:g}")
    said = None
    while True:
        with closing(connect()) as conn:
            last = last_day_in_db(conn)
        pending = [int(p.name[3:5]) for p in out.glob("day*.done") if int(p.name[3:5]) > last]
        if pending:                                     # the worker still has a full day to process
            if said != "worker":
                log(f"Waiting for the worker to process day {min(pending)}...")
                said = "worker"
            time.sleep(poll)
            continue
        day = last + 1
        if day > to_day:
            if said != "end":
                log(f"All days up to {to_day} were played. Nothing left to do.")
                said = "end"
            time.sleep(poll * 10)                       # stay up quietly (the container keeps running)
            continue
        said = None
        replay_day(source, day, out, batch_minutes, speed, resume=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="raw events: .csv, .csv.gz or the big .parquet")
    parser.add_argument("--day", type=int, help="play this one day and exit")
    parser.add_argument("--follow", action="store_true", help="feeder: keep playing the next day after the last one in SQL")
    parser.add_argument("--to-day", type=int, default=58, help="feeder: last day to play (58 = end of the dataset)")
    parser.add_argument("--batch-minutes", type=int, default=15)
    parser.add_argument("--speed", type=float, default=720, help="simulated seconds per real second (1 = real time, 0 = no wait)")
    parser.add_argument("--out", default=str(INCOMING))
    args = parser.parse_args()
    if args.follow == (args.day is not None):
        parser.error("use either --day N (one day) or --follow (feeder)")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    source = Path(args.source)
    if not source.is_absolute():
        source = ROOT / source

    if args.follow:
        follow(source, out, args.to_day, args.batch_minutes, args.speed)
        return
    done = out / f"day{args.day:02d}.done"
    if done.exists() or any(out.glob(f"day{args.day:02d}_*.csv.gz")):
        sys.exit(f"Day {args.day} is already in {out}. Delete its files to replay it again.")
    replay_day(source, args.day, out, args.batch_minutes, args.speed)


if __name__ == "__main__":
    main()
