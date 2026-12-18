"""Step 2c: user-day and source computer-day features, computed one day at a time.

The notebook computed "is this server new for this user?" with MIN(day) over the whole
58-day table. In production we only have the past, so we keep a `History` (the model's
memory) with every pair already seen, and update it after scoring each day:

    user_dst   user -> destination server pairs already seen
    user_src   user -> source computer pairs already seen (also: source -> user)
    src_dst    source computer -> destination server pairs already seen
    src_first  first day each source computer was seen
    user_stats running sums of log1p(n_dst) and log1p(n_src) per user (for the z-scores)
"""
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from .config import RARE_DST_USERS, SRC_COUNT_COLS

STATE_TABLES = ["user_dst", "user_src", "src_dst", "src_first", "user_stats"]


def _empty_state() -> dict:
    return {
        "user_dst": pd.DataFrame({"user": pd.Series(dtype=str), "dst_comp": pd.Series(dtype=str)}),
        "user_src": pd.DataFrame({"user": pd.Series(dtype=str), "src_comp": pd.Series(dtype=str)}),
        "src_dst": pd.DataFrame({"src_comp": pd.Series(dtype=str), "dst_comp": pd.Series(dtype=str)}),
        "src_first": pd.DataFrame({"src_comp": pd.Series(dtype=str), "first_day": pd.Series(dtype="int32")}),
        "user_stats": pd.DataFrame({"user": pd.Series(dtype=str),
                                    **{c: pd.Series(dtype=float) for c in
                                       ["k", "s_dst", "ss_dst", "s_src", "ss_src"]}}),
    }


@dataclass
class History:
    """Everything seen before the day being scored."""
    tables: dict = field(default_factory=_empty_state)
    last_day: int = 0

    # ---------- persistence ----------
    def save(self, folder: Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        for name in STATE_TABLES:
            self.tables[name].to_parquet(folder / f"{name}.parquet", index=False)
        (folder / "last_day.txt").write_text(str(self.last_day))

    @classmethod
    def load(cls, folder: Path) -> "History":
        folder = Path(folder)
        tables = {name: pd.read_parquet(folder / f"{name}.parquet") for name in STATE_TABLES}
        return cls(tables=tables, last_day=int((folder / "last_day.txt").read_text()))

    # ---------- daily update ----------
    def update(self, uds_day: pd.DataFrame, udm_day: pd.DataFrame, day: int) -> None:
        """Add one day of activity to the history (call after scoring that day)."""
        t = self.tables
        t["user_dst"] = _union(t["user_dst"], uds_day[["user", "dst_comp"]])
        t["user_src"] = _union(t["user_src"], uds_day[["user", "src_comp"]])
        t["src_dst"] = _union(t["src_dst"], uds_day[["src_comp", "dst_comp"]])
        new_src = pd.DataFrame({"src_comp": uds_day["src_comp"].unique()})
        new_src = new_src[~new_src["src_comp"].isin(t["src_first"]["src_comp"])].assign(first_day=day)
        t["src_first"] = pd.concat([t["src_first"], new_src], ignore_index=True)

        x = udm_day[["user"]].assign(k=1.0,
                                     s_dst=np.log1p(udm_day["n_dst"]), s_src=np.log1p(udm_day["n_src"]))
        x["ss_dst"], x["ss_src"] = x["s_dst"] ** 2, x["s_src"] ** 2
        t["user_stats"] = (pd.concat([t["user_stats"], x], ignore_index=True)
                           .groupby("user", as_index=False).sum())
        self.last_day = day


def _union(seen: pd.DataFrame, today: pd.DataFrame) -> pd.DataFrame:
    return pd.concat([seen, today.drop_duplicates()], ignore_index=True).drop_duplicates(ignore_index=True)


def _flag_new(uds_day: pd.DataFrame, hist: History) -> pd.DataFrame:
    """Add new_dst / new_src_for_user / new_dst_for_src flags to today's uds rows."""
    t = hist.tables
    df = uds_day.copy()
    df["new_dst"] = ~_in_pairs(df, t["user_dst"], ["user", "dst_comp"])
    df["new_src"] = ~_in_pairs(df, t["user_src"], ["user", "src_comp"])
    df["new_src_dst"] = ~_in_pairs(df, t["src_dst"], ["src_comp", "dst_comp"])
    df["ntlm"] = df["ntlm_net"] > 0
    return df


def _in_pairs(df: pd.DataFrame, seen: pd.DataFrame, cols: list) -> np.ndarray:
    key = pd.MultiIndex.from_frame(df[cols].astype(str))
    return key.isin(pd.MultiIndex.from_frame(seen[cols].astype(str)))


def user_day_features(uds_day: pd.DataFrame, udm_day: pd.DataFrame, hist: History) -> pd.DataFrame:
    """User-day features for one day, using only `hist` (previous days) as the past."""
    df = _flag_new(uds_day, hist)

    # Popularity of each server: distinct users seen so far, including today
    pop = pd.concat([hist.tables["user_dst"], df[["user", "dst_comp"]]]).drop_duplicates()
    pop = pop.groupby("dst_comp")["user"].size().rename("n_users")
    df["rare_dst"] = df["dst_comp"].map(pop) < RARE_DST_USERS

    agg = duckdb.sql("""
        SELECT user,
               SUM(ntlm_net)                                                    AS ntlm_net_logons,
               COUNT(DISTINCT CASE WHEN new_dst THEN dst_comp END)              AS n_new_dst,
               COUNT(DISTINCT CASE WHEN new_dst AND rare_dst THEN dst_comp END) AS n_new_rare_dst,
               COUNT(DISTINCT CASE WHEN new_src THEN src_comp END)              AS n_new_src,
               COUNT(DISTINCT CASE WHEN ntlm THEN dst_comp END)                 AS n_dst_ntlm,
               COUNT(DISTINCT CASE WHEN ntlm AND new_dst THEN dst_comp END)     AS n_new_dst_ntlm,
               COUNT(DISTINCT CASE WHEN ntlm AND new_src THEN src_comp END)     AS n_new_src_ntlm
        FROM df GROUP BY user
    """).df()

    feat = udm_day.merge(agg, on="user", how="left").fillna(0)
    for c in ["ntlm_net_logons", "n_dst_ntlm", "n_new_dst_ntlm", "n_new_src_ntlm",
              "n_new_dst", "n_new_rare_dst", "n_new_src", "n_src"]:
        feat[f"log_{c}"] = np.log1p(feat[c])

    # Deviation from the user's own past active days (expanding mean / sample std)
    st = feat[["user"]].merge(hist.tables["user_stats"], on="user", how="left").fillna(0)
    feat["n_hist_days"] = st["k"].astype(int).values
    for c in ["dst", "src"]:
        x = np.log1p(feat[f"n_{c}"]).values
        k, s, ss = st["k"].values, st[f"s_{c}"].values, st[f"ss_{c}"].values
        with np.errstate(divide="ignore", invalid="ignore"):
            mean = np.where(k > 0, s / k, np.nan)
            var = np.where(k > 1, (ss - k * mean ** 2) / (k - 1), np.nan)
        std = np.sqrt(np.clip(var, 0, None))
        z = (x - mean) / (np.nan_to_num(std, nan=0.0) + 1)
        feat[f"z_n_{c}"] = np.nan_to_num(z, nan=0.0)
    return feat


def src_day_features(uds_day: pd.DataFrame, hist: History, day: int) -> pd.DataFrame:
    """Source computer-day features for one day, using only `hist` as the past."""
    df = _flag_new(uds_day, hist)
    feat = duckdb.sql("""
        SELECT src_comp,
               COUNT(DISTINCT user)                                             AS n_users,
               COUNT(DISTINCT CASE WHEN ntlm THEN user END)                     AS n_users_ntlm,
               COUNT(DISTINCT CASE WHEN new_src THEN user END)                  AS n_new_users,
               COUNT(DISTINCT CASE WHEN new_src AND ntlm THEN user END)         AS n_new_users_ntlm,
               COUNT(DISTINCT dst_comp)                                         AS n_dst,
               COUNT(DISTINCT CASE WHEN ntlm THEN dst_comp END)                 AS n_dst_ntlm,
               COUNT(DISTINCT CASE WHEN new_src_dst THEN dst_comp END)          AS n_new_dst,
               COUNT(DISTINCT CASE WHEN new_src_dst AND ntlm THEN dst_comp END) AS n_new_dst_ntlm,
               SUM(n)                                                           AS logins,
               SUM(ntlm_net)                                                    AS ntlm_net_logons
        FROM df GROUP BY src_comp
    """).df()
    first = feat[["src_comp"]].merge(hist.tables["src_first"], on="src_comp", how="left")
    feat["src_age_days"] = (day - first["first_day"].fillna(day)).astype(int).values
    for c in SRC_COUNT_COLS:
        feat[f"log_{c}"] = np.log1p(feat[c].astype(float))
    feat["ntlm_share"] = feat["ntlm_net_logons"] / feat["logins"]
    return feat
