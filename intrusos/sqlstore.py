"""Step 9: the feature store in SQL Server. Same job as store.FeatureStore (parquet files),
but everything lives in tables of IncidentsDB:

    stage.AccessDaily, stage.UserDaily   each processed day, aggregated (input)
    mem.UserDst, mem.UserSrc, mem.SrcDst, mem.SrcFirst, view mem.UserStats   the memory
    feat.UserFeatures, feat.SrcFeatures  features of every processed day (training data)

The memory is never edited by Python: after inserting a day in stage, the procedure
mem.usp_AddDay adds its new pairs. To forget days: EXEC dbo.usp_DeleteFromDay @day = N (admin).
"""
import pandas as pd

from .db import insert_df, read_sql
from .features import History, src_day_features, user_day_features

# SQL Server reserves the word USER, so the column is called user_name in the database
TO_SQL = {"user": "user_name"}
FROM_SQL = {"user_name": "user"}


def _read(conn, sql: str) -> pd.DataFrame:
    return read_sql(conn, sql).rename(columns=FROM_SQL)


def _append(conn, df: pd.DataFrame, table: str) -> None:
    insert_df(conn, df.rename(columns=TO_SQL), table)


def add_day_to_memory(conn, day: int) -> None:
    """New pairs of the day (already in stage) go to the memory tables."""
    conn.cursor().execute("EXEC mem.usp_AddDay @day = ?", day)


def last_day_in_db(conn) -> int:
    """Last day processed (0 if the database is empty)."""
    return int(conn.cursor().execute("SELECT COALESCE(MAX(day), 0) FROM stage.UserDaily").fetchone()[0])


class SqlFeatureStore:
    def __init__(self, conn):
        self.conn = conn
        self.history = self._load_history(conn)

    @staticmethod
    def _load_history(conn) -> History:
        tables = {
            "user_dst": _read(conn, "SELECT user_name, dst_comp FROM mem.UserDst"),
            "user_src": _read(conn, "SELECT user_name, src_comp FROM mem.UserSrc"),
            "src_dst": _read(conn, "SELECT src_comp, dst_comp FROM mem.SrcDst"),
            "src_first": _read(conn, "SELECT src_comp, first_day FROM mem.SrcFirst"),
            "user_stats": _read(conn, "SELECT user_name, k, s_dst, ss_dst, s_src, ss_src FROM mem.UserStats"),
        }
        tables["src_first"]["first_day"] = tables["src_first"]["first_day"].astype("int32")
        for c in ["k", "s_dst", "ss_dst", "s_src", "ss_src"]:
            tables["user_stats"][c] = tables["user_stats"][c].astype(float)
        return History(tables=tables, last_day=last_day_in_db(conn))

    @property
    def last_day(self) -> int:
        return self.history.last_day

    def features_for_day(self, uds_day: pd.DataFrame, udm_day: pd.DataFrame, day: int):
        """Features of one day with the memory of the previous days (does not change anything)."""
        if day <= self.last_day:
            raise ValueError(f"Day {day} is already in the store (last day {self.last_day})")
        fu = user_day_features(uds_day, udm_day, self.history).assign(day=day)
        fs = src_day_features(uds_day, self.history, day).assign(day=day)
        return fu, fs

    def save_day(self, day: int, uds_day: pd.DataFrame, udm_day: pd.DataFrame,
                 fu: pd.DataFrame, fs: pd.DataFrame) -> None:
        """Write one day (activity + features) and update the memory. The caller commits."""
        save_activity(self.conn, day, uds_day, udm_day)
        _append(self.conn, fu, "feat.UserFeatures")
        _append(self.conn, fs, "feat.SrcFeatures")

    def training_data(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """All feature rows (for train.py and for the score reference)."""
        return (_read(self.conn, "SELECT * FROM feat.UserFeatures ORDER BY day, user_name"),
                _read(self.conn, "SELECT * FROM feat.SrcFeatures ORDER BY day, src_comp"))


def save_activity(conn, day: int, uds_day: pd.DataFrame, udm_day: pd.DataFrame) -> None:
    """One day of aggregated activity to stage, then its new pairs to the memory."""
    _append(conn, uds_day.assign(ntlm_net=uds_day["ntlm_net"].astype(int))
            [["day", "user", "src_comp", "dst_comp", "n", "ntlm_net"]], "stage.AccessDaily")
    _append(conn, udm_day[["day", "user", "logins", "n_dst", "n_src", "ntlm_share"]], "stage.UserDaily")
    add_day_to_memory(conn, day)
