"""Step 9: one-time migration of the memory (days 1..N of the parquet feature store) to SQL Server.

Loads, for every day already in data/store/:
    stage.AccessDaily and stage.UserDaily   from data/uds.parquet and data/user_day_metrics.parquet
    feat.UserFeatures and feat.SrcFeatures  from data/store/features_*.parquet
and then builds the memory day by day with mem.usp_AddDay. Finally it checks that the memory
in SQL has exactly the same pairs as the parquet one.

Usage (from the project root, once):  python scripts/migrate_to_sql.py
"""
import sys
import time
from pathlib import Path

from contextlib import closing

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA
from intrusos.db import connect
from intrusos.sqlstore import SqlFeatureStore, _append, last_day_in_db, save_activity
from intrusos.store import FeatureStore


def main(conn=None):
    with closing(conn or connect()) as conn:
        migrate(conn)


def migrate(conn):
    if last_day_in_db(conn) > 0:
        sys.exit("The database already has data. To start over (admin): EXEC dbo.usp_DeleteFromDay @day = 1")

    store = FeatureStore()                             # the parquet store
    n = store.last_day
    t0 = time.time()
    uds = pd.read_parquet(DATA / "uds.parquet", filters=[("day", "<=", n)])
    udm = pd.read_parquet(DATA / "user_day_metrics.parquet", filters=[("day", "<=", n)],
                          columns=["user", "day", "logins", "n_dst", "n_src", "ntlm_share"])
    print(f"Migrating days 1-{n}: {len(uds):,} activity rows, {len(udm):,} user-days, "
          f"{len(store.user):,} + {len(store.src):,} feature rows")

    try:                                               # all or nothing
        for day in range(1, n + 1):
            save_activity(conn, day, uds[uds["day"] == day], udm[udm["day"] == day])
            print(f"  day {day}: {(uds['day'] == day).sum():,} activity rows ({time.time() - t0:.0f}s)")
        _append(conn, store.user, "feat.UserFeatures")
        _append(conn, store.src, "feat.SrcFeatures")
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    # Check: same memory in SQL as in parquet
    sql = SqlFeatureStore(conn).history
    ok = sql.last_day == n
    for name in ["user_dst", "user_src", "src_dst", "src_first", "user_stats"]:
        a, b = len(sql.tables[name]), len(store.history.tables[name])
        ok &= a == b
        print(f"  {name:<10} SQL {a:>9,}  parquet {b:>9,}  {'OK' if a == b else 'DIFFERENT'}")
    print(f"{'Migration OK' if ok else 'Migration with DIFFERENCES'}: memory until day {sql.last_day} "
          f"({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
