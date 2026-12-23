"""Step 10: email the day's alerts to the security team.

Reads the results the worker already saved in SQL (ml.Runs and the ml.Alerts view), builds an
HTML email (summary + top computers + top users) and sends it by SMTP. Every attempt, sent or
failed, is logged in ml.Notifications, so SSMS shows what was sent, and a day is never sent twice.

The worker calls notify_day() right after saving a day. It can also be run by hand:
    python scripts/notify.py --day 9             # send day 9 (skipped if it was already sent)
    python scripts/notify.py --day 9 --force     # send it again
    python scripts/notify.py --day 9 --dry-run   # write the email to data/stream/day09_email.html, send nothing

Settings come from .env (never from the code):
    SMTP_USER=...@gmail.com   SMTP_PASSWORD=<Google app password>   ALERT_TO=a@x.com,b@y.com
    optional: SMTP_HOST (smtp.gmail.com), SMTP_PORT (587), ALERT_FROM (= SMTP_USER), ALERT_TOP (10),
              DASHBOARD_URL (link at the end of the email)
If SMTP_USER is not set, notifications are simply skipped (the detection keeps working).
"""
import argparse
import html
import os
import smtplib
import ssl
import sys
import time
from contextlib import closing
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos.config import DATA, ROOT
from intrusos import secrets
from intrusos.db import connect, insert_df, read_sql


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def settings() -> dict:
    load_dotenv(ROOT / ".env")
    secrets.load()                                   # step 18: SMTP_PASSWORD from Key Vault, if configured
    user = os.getenv("SMTP_USER", "").strip()
    return {
        "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": user,
        "password": os.getenv("SMTP_PASSWORD", "").replace(" ", ""),   # Google shows it in groups of 4
        "sender": os.getenv("ALERT_FROM", user),
        "to": [a.strip() for a in os.getenv("ALERT_TO", user).split(",") if a.strip()],
        "top": int(os.getenv("ALERT_TOP", "10")),
    }


def already_sent(conn, day: int) -> bool:
    n = read_sql(conn, "SELECT COUNT(*) AS n FROM ml.Notifications WHERE day = ? AND status = 'sent'", (day,))
    return int(n["n"].iloc[0]) > 0


def _table(df: pd.DataFrame) -> str:
    head = "".join(f"<th style='text-align:left;padding:4px 10px;border-bottom:1px solid #999'>{html.escape(c)}</th>"
                   for c in df.columns)
    rows = "".join("<tr>" + "".join(f"<td style='padding:4px 10px'>{html.escape(str(v))}</td>" for v in r) + "</tr>"
                   for r in df.itertuples(index=False))
    return f"<table style='border-collapse:collapse;font-family:Arial;font-size:13px'><tr>{head}</tr>{rows}</table>"


def build_email(conn, day: int, cfg: dict) -> tuple[EmailMessage, dict]:
    """The email of one day, from what the worker saved in SQL."""
    run = read_sql(conn, "SELECT * FROM ml.Runs WHERE day = ?", (day,))
    if run.empty:
        raise ValueError(f"Day {day} is not in ml.Runs: the worker has not processed it yet")
    run = run.iloc[0]
    alerts = read_sql(conn, "SELECT kind, entity, rank_in_day, score, via_computer, n_users_ntlm, n_new_users_ntlm "
                            "FROM ml.Alerts WHERE day = ? ORDER BY kind, rank_in_day", (day,))
    top = cfg["top"]
    comp = alerts[alerts["kind"] == "computer"].head(top)
    comp = pd.DataFrame({"#": comp["rank_in_day"], "Source computer": comp["entity"],
                         "Score": comp["score"].astype(float).round(3),
                         "Users via NTLM": comp["n_users_ntlm"].astype("Int64"),
                         "New users via NTLM": comp["n_new_users_ntlm"].astype("Int64")})
    users = alerts[alerts["kind"] == "user"].head(top)
    users = pd.DataFrame({"#": users["rank_in_day"], "User": users["entity"],      # (their score is the
                          "Flagged via computer": users["via_computer"].fillna("-")})  # computer's: not shown)
    n_u, n_c = int(run["user_alerts"]), int(run["computer_alerts"])
    try:                                          # drift line (step 12); skipped if there is no drift yet
        dr = read_sql(conn, "SELECT entity, feature, psi FROM ml.Drift WHERE day = ? AND status = 'drift' "
                            "ORDER BY psi DESC", (day,))
        n_dr = len(read_sql(conn, "SELECT feature FROM ml.Drift WHERE day = ?", (day,)))
    except Exception:
        dr, n_dr = pd.DataFrame(), 0
    if not n_dr:
        drift_line = ""
    elif dr.empty:
        drift_line = "Data drift: none, the day looks like the training days."
    else:
        names = ", ".join(f"{f} ({e})" for e, f in zip(dr["entity"], dr["feature"]))
        drift_line = (f"Data drift on {len(dr)} of {n_dr} features: {names}. "
                      f"If it lasts several days, consider retraining the model.")

    url = os.getenv("DASHBOARD_URL", "").strip()       # optional: link to the dashboard
    footer = f"Full list in the dashboard: {url}" if url else "Full list: database IncidentsDB, view ml.Alerts."
    footer_html = (f"Full list in the <a href='{html.escape(url)}'>dashboard</a>." if url
                   else html.escape(footer))

    cert_line = secrets.cert_warning()                 # step 18: Key Vault certificate about to expire
    msg = EmailMessage()
    msg["Subject"] = f"[Intrusion detection] Day {day}: {n_c} computer alerts, {n_u} user alerts"
    msg["From"] = cfg["sender"]
    msg["To"] = ", ".join(cfg["to"])
    summary = (f"Day {day} was processed with model {run['model_version']}: "
               f"{int(run['access_attempts']):,} access attempts, {int(run['users']):,} users, "
               f"{int(run['computers']):,} source computers.")
    text = ([f"WARNING: {cert_line}", ""] if cert_line else []) + [summary] + ([drift_line] if drift_line else []) + ["", f"Top {len(comp)} of {n_c} computer alerts:", comp.to_string(index=False), "",
            f"Top {len(users)} of {n_u} user alerts:", users.to_string(index=False), "",
            footer]
    msg.set_content("\n".join(text))
    msg.add_alternative(
        f"<div style='font-family:Arial;font-size:14px'>"
        + (f"<p style='background:#fff4ce;border-left:4px solid #c19c00;padding:8px 12px'>"
           f"⚠️ {html.escape(cert_line)}</p>" if cert_line else "") +
        f"<p>{html.escape(summary)}</p>"
        + (f"<p>{html.escape(drift_line)}</p>" if drift_line else "") +
        f"<h3>Computers: top {len(comp)} of {n_c} alerts</h3>{_table(comp)}"
        f"<h3>Users: top {len(users)} of {n_u} alerts</h3>{_table(users)}"
        f"<p style='color:#666;font-size:12px'>{footer_html}</p></div>",
        subtype="html")
    return msg, {"user_alerts": n_u, "computer_alerts": n_c}


def send(msg: EmailMessage, cfg: dict) -> None:
    with smtplib.SMTP(cfg["host"], cfg["port"], timeout=30) as smtp:
        smtp.starttls(context=ssl.create_default_context())   # encrypted from here on
        smtp.login(cfg["user"], cfg["password"])
        smtp.send_message(msg)


def record(conn, day: int, cfg: dict, counts: dict, status: str, error: str | None = None) -> None:
    insert_df(conn, pd.DataFrame([{
        "day": day, "channel": "email", "recipients": ", ".join(cfg["to"])[:400],
        "user_alerts": counts.get("user_alerts", 0), "computer_alerts": counts.get("computer_alerts", 0),
        "status": status, "error": (error or None) and error[:1000],
    }]), "ml.Notifications")
    conn.commit()


def notify_day(conn, day: int, force: bool = False) -> str:
    """Send the email of one day. Never raises: a failed email must not stop the detection."""
    cfg = settings()
    if not cfg["user"]:
        log(f"Day {day}: email not configured (no SMTP_USER in .env), notification skipped.")
        return "not configured"
    if not force and already_sent(conn, day):
        log(f"Day {day}: email already sent before, skipped (use --force to send it again).")
        return "already sent"
    counts = {}
    try:
        msg, counts = build_email(conn, day, cfg)
        send(msg, cfg)
    except Exception as e:                       # SMTP down, wrong password, ...: log it in SQL
        error = f"{type(e).__name__}: {e}"
        log(f"Day {day}: email FAILED: {error}")
        try:
            record(conn, day, cfg, counts, "failed", error)
        except Exception as e2:
            log(f"Day {day}: could not log the failure in SQL either: {e2}")
        return "failed"
    record(conn, day, cfg, counts, "sent")
    log(f"Day {day}: email sent to {', '.join(cfg['to'])}.")
    return "sent"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--day", type=int, required=True)
    parser.add_argument("--force", action="store_true", help="send even if it was already sent")
    parser.add_argument("--dry-run", action="store_true", help="save the email as HTML, send nothing")
    args = parser.parse_args()
    with closing(connect()) as conn:
        if args.dry_run:
            msg, _ = build_email(conn, args.day, settings())
            out = DATA / "stream" / f"day{args.day:02d}_email.html"
            out.write_text(msg.get_body(("html",)).get_content(), encoding="utf-8")
            log(f"Subject: {msg['Subject']}")
            log(f"Email saved in {out} (nothing was sent).")
        else:
            status = notify_day(conn, args.day, args.force)
            sys.exit(0 if status in ("sent", "already sent") else 1)


if __name__ == "__main__":
    main()
