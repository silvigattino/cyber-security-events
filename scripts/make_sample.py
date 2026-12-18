"""Step 4: small sample of raw authentication events of one day, for tests and API demos.

The cloud API can't receive 3 GB of logs, and tests must run in seconds, so we keep:
  - every event originating from the red team's main foothold (C17693), and
  - all events of N random "normal-sized" users (fewer than MAX_EVENTS events that day).
The sample keeps the raw LANL format (same columns as auth.txt), so it goes through the
whole pipeline: clean_events -> aggregates -> features -> scores.

Usage (from the project root):  python scripts/make_sample.py --day 9
"""
import argparse
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA, ROOT

parser = argparse.ArgumentParser()
parser.add_argument("--day", type=int, default=9)
parser.add_argument("--users", type=int, default=300, help="random normal users to keep")
parser.add_argument("--max-events", type=int, default=2000, help="skip users busier than this")
parser.add_argument("--foothold", default="C17693")
args = parser.parse_args()

src = (DATA / "auth_users.parquet").as_posix()
t0, t1 = (args.day - 1) * 86400, args.day * 86400
out = ROOT / "samples" / f"day{args.day:02d}_sample.csv.gz"
out.parent.mkdir(exist_ok=True)

con = duckdb.connect()
con.execute(f"""
    CREATE TEMP TABLE day AS
    SELECT *, split_part(src_user, '@', 1) AS u
    FROM read_parquet('{src}')
    WHERE time >= {t0} AND time < {t1}
""")
con.execute(f"""
    CREATE TEMP TABLE picked AS
    SELECT u FROM (SELECT u, COUNT(*) AS n FROM day GROUP BY u)
    WHERE n < {args.max_events}
    ORDER BY hash(u || '42')               -- reproducible "random" choice
    LIMIT {args.users}
""")
con.execute(f"""
    COPY (
        SELECT time, src_user, dst_user, src_comp, dst_comp, auth_type, logon_type, orientation,
               CASE WHEN success THEN 'Success' ELSE 'Fail' END AS success
        FROM day
        WHERE src_comp = '{args.foothold}' OR u IN (SELECT u FROM picked)
        ORDER BY time
    ) TO '{out.as_posix()}' (HEADER, COMPRESSION gzip)
""")
n, users, foot = con.execute(f"""
    SELECT COUNT(*), COUNT(DISTINCT split_part(src_user, '@', 1)),
           SUM((src_comp = '{args.foothold}')::INT)
    FROM read_csv('{out.as_posix()}')
""").fetchone()
print(f"{out}: {n:,} events, {users} users, {foot:,} from {args.foothold} "
      f"({out.stat().st_size / 1024:.0f} KB)")