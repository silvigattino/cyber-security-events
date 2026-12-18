"""Step 2d: single alert list of user-days (Step 13b of the notebook).

Each user-day gets its own score and the score of the most suspicious source computer it used
via NTLM that day. Both are converted to historical percentiles (rank against all scores of
previous days) and combined with max (find as many compromised accounts as possible) or
mean (both views must agree: best to detect that an intrusion is happening).
"""
import numpy as np
import pandas as pd


def historical_pct(scores: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Fraction of reference scores (previous days) at or below each score."""
    ref = np.sort(reference) if len(reference) else np.sort(scores)   # first day: compare with itself
    return np.searchsorted(ref, scores, side="right") / len(ref)


def combine(user_scored: pd.DataFrame, src_scored: pd.DataFrame, uds_day: pd.DataFrame,
            user_ref: np.ndarray, src_ref: np.ndarray, rule: str = "max") -> pd.DataFrame:
    """Ranked user-day list for one day.

    user_scored: columns user, score (user-day model)
    src_scored:  columns src_comp, score (source-day model)
    uds_day:     today's user/source/destination table, to link users to the computers they used via NTLM
    user_ref, src_ref: scores of previous days, for the historical percentiles
    """
    u = user_scored[["user", "score"]].copy()
    u["user_pct"] = historical_pct(u["score"].values, user_ref)
    s = src_scored[["src_comp", "score"]].copy()
    s["src_pct"] = historical_pct(s["score"].values, src_ref)

    links = uds_day.loc[uds_day["ntlm_net"] > 0, ["user", "src_comp"]].drop_duplicates()
    links = links.merge(s[["src_comp", "src_pct"]], on="src_comp")
    worst = links.sort_values("src_pct", ascending=False).drop_duplicates("user")
    worst = worst.rename(columns={"src_comp": "worst_src"})

    out = u.merge(worst, on="user", how="left").fillna({"src_pct": 0.0})
    if rule == "max":
        out["combined"] = np.maximum(out["user_pct"], out["src_pct"])
    elif rule == "mean":
        out["combined"] = (out["user_pct"] + out["src_pct"]) / 2
    else:
        raise ValueError("rule must be 'max' or 'mean'")
    out["combined"] += 1e-3 * out["user_pct"]                 # tie-break, as in the notebook
    out["rank_in_day"] = out["combined"].rank(ascending=False, method="min").astype(int)
    return out.sort_values("rank_in_day").reset_index(drop=True)