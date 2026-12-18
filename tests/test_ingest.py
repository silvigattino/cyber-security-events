"""Step 2b tests: cleaning rules and daily aggregates on a tiny hand-made batch."""
import pandas as pd

from intrusos.ingest import aggregate_uds, clean_events, user_day_metrics

RAW = pd.DataFrame([
    # time,   src_user,             dst_user,  src,  dst,  auth_type,  logon_type, orientation, success
    [100,     "U1@DOM1",            "U1@DOM1", "C1", "C2", "NTLM",     "Network",  "LogOn",     "Success"],
    [200,     "U1@?",               "U1@?",    "C1", "C3", "Kerberos", "Network",  "TGS",       "Fail"],
    [300,     "U1@DOM1",            "U1@DOM1", "C1", "C2", "NTLM",     "Network",  "LogOff",    "Success"],
    [86405,   "C5$@DOM1",           "C5$@DOM1", "C5", "C2", "Kerberos", "Network", "LogOn",     "Success"],
    [86407,   "ANONYMOUS LOGON@C2", "x",       "C9", "C2", "NTLM",     "Network",  "LogOn",     "Success"],
    [86409,   "U2@DOM1",            "U2@DOM1", "C4", "C2", "?",        "Network",  "LogOn",     "Success"],
], columns=["time", "src_user", "dst_user", "src_comp", "dst_comp",
            "auth_type", "logon_type", "orientation", "success"])


def test_clean_events_rules():
    ev = clean_events(RAW)
    assert len(ev) == 3                                  # LogOff, machine account and ANONYMOUS dropped
    assert set(ev["user"]) == {"U1", "U2"}               # U1@DOM1 and U1@? are the same user
    assert ev["day"].tolist() == [1, 1, 2]
    assert ev["success"].tolist() == [True, False, True]


def test_aggregate_uds():
    uds = aggregate_uds(clean_events(RAW)).sort_values(["user", "dst_comp"]).reset_index(drop=True)
    assert uds[["user", "day", "src_comp", "dst_comp"]].values.tolist() == [
        ["U1", 1, "C1", "C2"], ["U1", 1, "C1", "C3"], ["U2", 2, "C4", "C2"]]
    assert uds["ntlm_net"].tolist() == [1, 0, 0]          # only NTLM + Network + LogOn counts


def test_user_day_metrics():
    ud = user_day_metrics(clean_events(RAW)).set_index("user")
    assert ud.loc["U1", "logins"] == 2
    assert ud.loc["U1", "n_dst"] == 2
    assert ud.loc["U1", "ntlm_share"] == 0.5
    