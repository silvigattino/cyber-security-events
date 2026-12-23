"""Step 11: dashboard for the security analyst. Read only, straight from SQL Server.

Shows the day in progress (batches already received, stage.IngestLog) and, for the day chosen: the day's numbers, the source computers in alert, the users in alert
grouped by the computer they came through, the alerts day by day, the history of any user or
computer, and the alert emails sent.

It connects with the read-only login DASHBOARD_USER / DASHBOARD_PASSWORD from .env
(sql/05_dashboard_user.sql): it can look, never change anything.
People sign in first (step 17, dashboard/auth.py): users and password hashes in app.DashboardUsers.

Run (from the project root):   streamlit run dashboard/app.py     ->  http://localhost:8501
In Docker: see guia_despliegue.md.
"""
import sys
from contextlib import closing
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos import db, secrets
from dashboard.auth import require_login
from dashboard.brand import ICON, title

st.set_page_config(page_title="Intrusion detection", page_icon=str(ICON), layout="wide")
require_login()                                            # step 17: nothing below runs without signing in

# Categorical slots 1 and 2 (blue, orange) of the validated palette: CVD-safe as a pair
KNOWN, NEW = "#257de0", "#f47230"
COMPUTERS, USERS = "#257de0", "#f47230"


@st.cache_data(ttl=60, show_spinner=False)
def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Run a SELECT with the read-only login. Cached 60 s, so new days show up within a minute."""
    with closing(db.connect("DASHBOARD_USER", "DASHBOARD_PASSWORD")) as conn:
        return db.read_sql(conn, sql, params)


try:
    runs = query("SELECT day, model_version, access_attempts, users, computers, user_alerts, "
                 "computer_alerts, seconds, processed_at FROM ml.Runs ORDER BY day")
except Exception as e:                                    # SQL Server down, wrong password, ...
    st.error(f"Cannot connect to the database: {e}")
    st.stop()

title("Intrusion detection: daily alerts")
if (cert_line := secrets.cert_warning()):                 # step 18: Key Vault certificate about to expire
    st.warning(cert_line, icon="⚠️")

# ---- Day in progress (step 16): batches already received of the day not scored yet ------------
try:
    arriving = query("SELECT day, batch, access_attempts, users, src_computers FROM stage.IngestLog "
                     "WHERE day = (SELECT MAX(day) FROM stage.IngestLog) AND day > "
                     "(SELECT COALESCE(MAX(day), 0) FROM ml.Runs) ORDER BY batch")
except Exception:                                          # stage.IngestLog not created yet (sql/09)
    arriving = pd.DataFrame()
if not arriving.empty:
    live_day, n = int(arriving["day"].iloc[0]), len(arriving)
    st.subheader(f"Day {live_day} in progress")
    st.caption("Logs arrive in 15-minute batches. The day is scored, and the email sent, when all 96 "
               "batches are in. Until then these are only arrival counts, not alerts.")
    st.progress(min(n / 96, 1.0), text=f"{n} of 96 batches received · last one {arriving['batch'].iloc[-1][:2]}:"
                                       f"{arriving['batch'].iloc[-1][2:]}")
    a1, a2 = st.columns(2)
    a1.metric("Access attempts so far", f"{int(arriving['access_attempts'].sum()):,}")
    a2.metric("Batches received", f"{n} / 96")
    hourly = (arriving.assign(hour=arriving["batch"].str[:2].astype(int))
              .groupby("hour", as_index=False)["access_attempts"].sum())
    hourly["access_attempts"] = hourly["access_attempts"].astype(int)
    live = (
        alt.Chart(hourly)
        .mark_bar(color=COMPUTERS, cornerRadiusEnd=4, stroke="white", strokeWidth=2)
        .encode(
            x=alt.X("hour:O", title="Hour of the simulated day", scale=alt.Scale(domain=list(range(24))),
                    axis=alt.Axis(labelAngle=0)),
            y=alt.Y("access_attempts:Q", title="Access attempts", axis=alt.Axis(format="~s")),
            tooltip=[alt.Tooltip("hour:O", title="Hour"),
                     alt.Tooltip("access_attempts:Q", title="Access attempts", format=",")],
        )
        .properties(height=200)
    )
    st.altair_chart(live, use_container_width=True)

if runs.empty:
    st.info("No day processed yet. The worker writes here when a day is complete.")
    st.stop()

# ---- Filters (one row, above everything) ----------------------------------------------------
days = runs["day"].astype(int).tolist()
f1, f2, f3, _ = st.columns([1, 1, 1, 3], vertical_alignment="bottom")
day = f1.selectbox("Day", days[::-1], index=0)             # newest first
top_n = f2.selectbox("Computers in the chart", [10, 15, 25, 50], index=1)
if f3.button("↻ Refresh data"):
    st.cache_data.clear()
    st.rerun()

run = runs[runs["day"] == day].iloc[0]
st.caption(f"Day {day} · model {run['model_version']} · processed {pd.Timestamp(run['processed_at']):%Y-%m-%d %H:%M} UTC "
           f"in {float(run['seconds']):.1f} s")

# ---- The day's numbers ------------------------------------------------------------------------
k = st.columns(5)
k[0].metric("Access attempts", f"{int(run['access_attempts']):,}")
k[1].metric("Users", f"{int(run['users']):,}")
k[2].metric("Source computers", f"{int(run['computers']):,}")
k[3].metric("Computer alerts", int(run["computer_alerts"]))
k[4].metric("User alerts", int(run["user_alerts"]))

alerts = query("SELECT kind, entity, rank_in_day, score, via_computer, n_users_ntlm, n_new_users_ntlm "
               "FROM ml.Alerts WHERE day = ? ORDER BY kind, rank_in_day", (day,))
comp = alerts[alerts["kind"] == "computer"].copy()
users = alerts[alerts["kind"] == "user"].copy()

# ---- Computers in alert -------------------------------------------------------------------------
st.subheader("Source computers in alert")
st.caption("Users who logged on through each computer with NTLM over the network: the ones it had "
           "already seen, and the ones new to it today. Many new users at once is the lateral-movement pattern.")
if comp.empty:
    st.write("No computer alerts this day.")
else:
    comp["n_users_ntlm"] = comp["n_users_ntlm"].astype(int)
    comp["n_new_users_ntlm"] = comp["n_new_users_ntlm"].astype(int)
    comp["score"] = comp["score"].astype(float).round(3)
    shown = comp.head(top_n)
    long = pd.concat([
        shown.assign(kind_users="Already known", users_n=shown["n_users_ntlm"] - shown["n_new_users_ntlm"], order=0),
        shown.assign(kind_users="New today", users_n=shown["n_new_users_ntlm"], order=1),
    ])
    chart = (
        alt.Chart(long)
        .mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2)   # 2px surface gap between segments
        .encode(
            y=alt.Y("entity:N", sort=shown["entity"].tolist(), title=None,
                    scale=alt.Scale(paddingInner=0.3), axis=alt.Axis(labelOverlap=False)),
            x=alt.X("sum(users_n):Q", title="Users via NTLM", axis=alt.Axis(format="d", tickMinStep=1)),
            color=alt.Color("kind_users:N", title=None,
                            scale=alt.Scale(domain=["Already known", "New today"], range=[KNOWN, NEW]),
                            legend=alt.Legend(orient="top")),
            order=alt.Order("order:Q"),
            tooltip=[alt.Tooltip("entity:N", title="Computer"), alt.Tooltip("rank_in_day:Q", title="Rank"),
                     alt.Tooltip("score:Q", title="Score", format=".3f"),
                     alt.Tooltip("n_users_ntlm:Q", title="Users via NTLM"),
                     alt.Tooltip("n_new_users_ntlm:Q", title="New today")],
        )
        .properties(height=max(200, 30 * len(shown)))
    )
    st.altair_chart(chart, use_container_width=True)
    with st.expander(f"All {len(comp)} computers in alert (table)"):
        st.dataframe(comp.rename(columns={"rank_in_day": "Rank", "entity": "Computer", "score": "Score",
                                          "n_users_ntlm": "Users via NTLM", "n_new_users_ntlm": "New today"})
                     [["Rank", "Computer", "Score", "Users via NTLM", "New today"]],
                     hide_index=True, use_container_width=True)

# ---- Users in alert, grouped by the computer they came through ----------------------------------
st.subheader("Users in alert")
if users.empty:
    st.write("No user alerts this day.")
else:
    users["via_computer"] = users["via_computer"].fillna("-")
    groups = (users.groupby("via_computer")
              .agg(n_users=("entity", "size"), best_rank=("rank_in_day", "min"),
                   users=("entity", lambda s: ", ".join(s.head(12)) + (" …" if len(s) > 12 else "")))
              .sort_values("best_rank").reset_index())
    st.caption("A user is flagged on its own behaviour or because it came through a computer in alert.")
    st.dataframe(groups.rename(columns={"via_computer": "Flagged via computer", "n_users": "Users",
                                        "best_rank": "Best rank", "users": "Who"}),
                 hide_index=True, use_container_width=True)
    with st.expander(f"All {len(users)} users in alert (table)"):
        st.dataframe(users.rename(columns={"rank_in_day": "Rank", "entity": "User", "via_computer": "Via computer"})
                     [["Rank", "User", "Via computer"]], hide_index=True, use_container_width=True)

# ---- Alerts day by day ------------------------------------------------------------------------
st.subheader("Alerts per day")
per_day = pd.concat([
    runs[["day", "computer_alerts"]].rename(columns={"computer_alerts": "alerts"}).assign(kind="Computers"),
    runs[["day", "user_alerts"]].rename(columns={"user_alerts": "alerts"}).assign(kind="Users"),
])
per_day["alerts"] = per_day["alerts"].astype(int)
bars = (
    alt.Chart(per_day)
    .mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2)
    .encode(
        x=alt.X("day:O", title="Day", axis=alt.Axis(labelAngle=0)),
        xOffset=alt.XOffset("kind:N", sort=["Computers", "Users"]),
        y=alt.Y("alerts:Q", title="Alerts", axis=alt.Axis(format="d", tickMinStep=1)),
        color=alt.Color("kind:N", title=None, sort=["Computers", "Users"],
                        scale=alt.Scale(domain=["Computers", "Users"], range=[COMPUTERS, USERS]),
                        legend=alt.Legend(orient="top")),
        tooltip=[alt.Tooltip("day:O", title="Day"), alt.Tooltip("kind:N", title="Alerts on"),
                 alt.Tooltip("alerts:Q", title="Alerts")],
    )
    .properties(height=260)
)
st.altair_chart(bars, use_container_width=True)

# ---- Data drift --------------------------------------------------------------------------------
st.subheader("Data drift")
st.caption("How much each day's data moved away from the days the model was trained on (PSI). "
           "Below 0.10 stable, 0.10 to 0.25 moderate, above 0.25 drift. Drift that lasts several days "
           "means the model should be retrained.")
try:
    drift = query("SELECT day, entity, feature, psi, status, mean_train, mean_day FROM ml.Drift ORDER BY day")
except Exception:                                          # ml.Drift not created yet (sql/07)
    drift = pd.DataFrame()
if drift.empty:
    st.write("No drift measured yet.")
else:
    drift["psi"] = drift["psi"].astype(float)
    drift["row"] = drift["entity"].map({"user": "User", "computer": "Computer"}) + " · " + drift["feature"]
    today = drift[drift["day"] == day]
    if not today.empty:
        n = today["status"].value_counts()
        d1, d2, d3 = st.columns(3)
        d1.metric(f"Drift (day {day})", f"{n.get('drift', 0)} of {len(today)} features")
        d2.metric("Moderate", int(n.get("moderate", 0)))
        d3.metric("Stable", int(n.get("stable", 0)))
    order = (drift.groupby("row")["psi"].max().sort_values(ascending=False).index.tolist())
    heat = (
        alt.Chart(drift)
        .mark_rect(stroke="white", strokeWidth=2, cornerRadius=2)
        .encode(
            x=alt.X("day:O", title="Day", axis=alt.Axis(labelAngle=0)),
            y=alt.Y("row:N", sort=order, title=None, axis=alt.Axis(labelLimit=320, labelOverlap=False)),
            color=alt.Color("status:N", title=None,
                            scale=alt.Scale(domain=["stable", "moderate", "drift"],
                                            range=["#cce3fd", "#6aabf1", "#1757ac"]),   # one blue ramp, light -> dark
                            legend=alt.Legend(orient="top")),
            tooltip=[alt.Tooltip("row:N", title="Feature"), alt.Tooltip("day:O", title="Day"),
                     alt.Tooltip("psi:Q", title="PSI", format=".3f"), alt.Tooltip("status:N", title="Status"),
                     alt.Tooltip("mean_train:Q", title="Mean in training", format=".3f"),
                     alt.Tooltip("mean_day:Q", title="Mean this day", format=".3f")],
        )
        .properties(height=24 * drift["row"].nunique())
    )
    st.altair_chart(heat, use_container_width=True)

# ---- Investigate a user or computer -----------------------------------------------------------
st.subheader("Investigate a user or computer")
who = st.text_input("User or computer (for example U9947 or C17693)", "").strip()
if who:
    hist = query("SELECT day, kind, rank_in_day, via_computer, n_users_ntlm, n_new_users_ntlm "
                 "FROM ml.Alerts WHERE entity = ? ORDER BY day", (who,))
    if hist.empty:
        st.write(f"**{who}** was never in alert.")
    else:
        st.write(f"**{who}** was in alert on {len(hist)} day(s).")
        hist["via_computer"] = hist["via_computer"].fillna("-")
        st.dataframe(hist.rename(columns={"day": "Day", "kind": "Type", "rank_in_day": "Rank",
                                          "via_computer": "Via computer", "n_users_ntlm": "Users via NTLM",
                                          "n_new_users_ntlm": "New today"}),
                     hide_index=True, use_container_width=True)

# ---- Emails sent ------------------------------------------------------------------------------
st.subheader("Alert emails")
mails = query("SELECT day, channel, recipients, status, error, sent_at FROM ml.Notifications ORDER BY sent_at DESC")
if mails.empty:
    st.write("No emails sent yet.")
else:
    st.dataframe(mails.rename(columns={"day": "Day", "channel": "Channel", "recipients": "To", "status": "Status",
                                       "error": "Error", "sent_at": "Sent at (UTC)"}),
                 hide_index=True, use_container_width=True)

