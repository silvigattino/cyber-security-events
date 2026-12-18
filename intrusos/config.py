"""Shared constants: the same values used in 01_exploration.ipynb."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MODELS = ROOT / "models"

# Access attempts only (LogOff rows are not access attempts)
ACCESS_ORIENTATIONS = ("LogOn", "TGS", "TGT")

# A server is "rare" if fewer than this many distinct users have used it
RARE_DST_USERS = 50

# User-day model: the 11 focused lateral-movement features (Step 5b)
USER_FEATURES = [
    "log_ntlm_net_logons", "ntlm_share", "log_n_dst_ntlm",
    "log_n_new_dst_ntlm", "log_n_new_src_ntlm",
    "log_n_new_dst", "log_n_new_rare_dst", "log_n_new_src",
    "log_n_src", "z_n_dst", "z_n_src",
]

# Source computer-day model (Step 11)
SRC_COUNT_COLS = [
    "n_users", "n_users_ntlm", "n_new_users", "n_new_users_ntlm",
    "n_dst", "n_dst_ntlm", "n_new_dst", "n_new_dst_ntlm",
    "logins", "ntlm_net_logons",
]
SRC_FEATURES = [f"log_{c}" for c in SRC_COUNT_COLS] + ["ntlm_share"]

# Isolation Forest settings and alert rule (Steps 5 and 11)
IFOREST_PARAMS = dict(n_estimators=200, max_samples=4096, random_state=42, n_jobs=-1)
ALERT_Q = 0.995            # alert threshold: 99.5th percentile of training scores
THRESHOLD_SAMPLE = 50_000  # training rows sampled to compute the threshold
TOP_K_USERS = 100          # analyst's daily review list
