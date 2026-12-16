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
--speed 0 means no waiting at all (as fast as possible).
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="raw events: .csv, .csv.gz or the big .parquet")
    parser.add_argument("--day", type=int, required=True)
    parser.add_argument("--batch-minutes", type=int, default=15)
    parser.add_argument("--speed", type=float, default=720, help="simulated seconds per real second (0 = no wait)")
    parser.add_argument("--out", default=str(INCOMING))
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    done = out / f"day{args.day:02d}.done"
    if done.exists() or any(out.glob(f"day{args.day:02d}_*.csv.gz")):
        sys.exit(f"Day {args.day} is already in {out}. Delete its files to replay it again.")

    source = Path(args.source)
    if not source.is_absolute():
        source = ROOT / source
    events = load_day(source, args.day)
    if events.empty:
        sys.exit(f"No events of day {args.day} in {source}")

    step = args.batch_minutes * 60
    day_start = (args.day - 1) * 86400
    batch = (events["time"] - day_start) // step
    print(f"Day {args.day}: {len(events):,} events -> {batch.nunique()} files of {args.batch_minutes} min in {out}")

    wait = step / args.speed if args.speed > 0 else 0
    for b in range(86400 // step):
        chunk = events[batch == b]
        if len(chunk):
            minute = b * args.batch_minutes
            name = f"day{args.day:02d}_{minute // 60:02d}{minute % 60:02d}.csv.gz"
            write_atomic(chunk, out / name)
            print(f"  {name}: {len(chunk):,} events")
        if wait:
            time.sleep(wait)

    done.write_text(f"{len(events)}\n")
    print(f"Day {args.day} complete: {done.name}")


if __name__ == "__main__":
    main()