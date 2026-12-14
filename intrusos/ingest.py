"""Step 2b: raw LANL authentication events -> clean access attempts -> daily aggregates.

Same logic as 01_auth_to_parquet.py and the `auth2` / `uds` / user-day queries of the notebook,
but working on any batch of events (one day, one hour, or a micro-batch from a stream).
"""
import duckdb
import pandas as pd

from .config import ACCESS_ORIENTATIONS

RAW_COLUMNS = ["time", "src_user", "dst_user", "src_comp", "dst_comp",
               "auth_type", "logon_type", "orientation", "success"]


def clean_events(raw: pd.DataFrame) -> pd.DataFrame:
    """Keep real-user access attempts and add user, domain, day and hour columns.

    - drops machine accounts (C...$) and ANONYMOUS
    - keeps only access attempts (LogOn, TGS, TGT); LogOff rows are not access attempts
    - user = name before '@' (U59@DOM1 and U59@? are the same person)
    - day 1..58 and hour 0..23, from seconds since the start of the dataset
    """
    missing = set(RAW_COLUMNS) - set(raw.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    df = raw[RAW_COLUMNS].copy()
    df["time"] = df["time"].astype("int64")
    if df["success"].dtype != bool:                     # raw text file has 'Success' / 'Fail'
        df["success"] = df["success"].astype(str).isin(["Success", "True", "true", "1"])

    name_domain = df["src_user"].astype(str).str.split("@", n=1, expand=True)
    df["user"] = name_domain[0]
    df["domain"] = name_domain[1].fillna("") if name_domain.shape[1] > 1 else ""
    real_user = ~df["user"].str.endswith("$") & ~df["user"].str.startswith("ANONYMOUS")
    access = df["orientation"].isin(ACCESS_ORIENTATIONS)
    df = df[real_user & access].copy()

    df["day"] = (df["time"] // 86400 + 1).astype("int32")
    df["hour"] = ((df["time"] % 86400) // 3600).astype("int8")
    return df.reset_index(drop=True)


def aggregate_uds(events: pd.DataFrame) -> pd.DataFrame:
    """User / day / source / destination table (the notebook's `uds`).

    n        = access attempts on that path
    ntlm_net = NTLM + Network + LogOn attempts: the pass-the-hash signature
    """
    return duckdb.sql("""
        SELECT user, day, src_comp, dst_comp,
               COUNT(*) AS n,
               SUM((auth_type = 'NTLM' AND logon_type = 'Network' AND orientation = 'LogOn')::INT) AS ntlm_net
        FROM events
        GROUP BY ALL
    """).df()


def user_day_metrics(events: pd.DataFrame) -> pd.DataFrame:
    """Per user-day counts used by the features (subset of the notebook's Step 2d table)."""
    return duckdb.sql("""
        SELECT user, day,
               COUNT(*)                         AS logins,
               COUNT(DISTINCT dst_comp)         AS n_dst,
               COUNT(DISTINCT src_comp)         AS n_src,
               AVG((auth_type = 'NTLM')::INT)   AS ntlm_share
        FROM events
        GROUP BY user, day
    """).df()
