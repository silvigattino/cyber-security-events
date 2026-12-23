"""Step 17: sign-in page for the dashboard. Nothing else runs until the user signs in.

Users and password hashes are in SQL (app.DashboardUsers, sql/10_dashboard_login.sql); every
attempt is logged in app.LoginAttempts. 5 wrong passwords in a row lock the user 15 minutes.
The session lasts while the browser tab is open: reloading the page asks again.
"""
import time
from contextlib import closing

import streamlit as st

from intrusos import db, passwords


def _client() -> str | None:
    """IP address of the visitor: the first one in X-Forwarded-For when behind the https proxy."""
    try:
        forwarded = st.context.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()[:100]
        return st.context.ip_address
    except Exception:
        return None


def _check(username: str, password: str) -> str:
    """ok, bad_password, unknown_user, locked or disabled. Logs the attempt in SQL."""
    with closing(db.connect("DASHBOARD_USER", "DASHBOARD_PASSWORD")) as conn:
        cur = conn.cursor()
        row = cur.execute("EXEC app.usp_GetLogin ?", username).fetchone()
        if row is None:
            passwords.verify_password(password, passwords.DUMMY_HASH)   # same delay as a real user
            result = "unknown_user"
        elif not row.is_active:
            result = "disabled"
        elif row.is_locked:
            result = "locked"
        else:
            result = "ok" if passwords.verify_password(password, row.password_hash) else "bad_password"
        locked = cur.execute("EXEC app.usp_RecordLogin ?, ?, ?", username, result, _client()).fetchone()
        conn.commit()
    if result == "bad_password" and locked and locked.is_locked:
        return "locked"
    return result


def require_login() -> str:
    """Return the signed-in user, or show the sign-in form and stop the page."""
    user = st.session_state.get("user")
    if user:
        with st.sidebar:
            st.caption(f"Signed in as **{user}**")
            if st.button("Sign out"):
                st.session_state.clear()
                st.rerun()
        return user

    _, middle, _ = st.columns([1, 1.4, 1])
    with middle:
        st.title("🛡️ Intrusion detection")
        with st.form("sign_in"):
            username = st.text_input("User", max_chars=50)
            password = st.text_input("Password", type="password")
            sent = st.form_submit_button("Sign in", use_container_width=True)
        if sent and username.strip() and password:
            try:
                result = _check(username.strip(), password)
            except Exception:
                st.error("Cannot reach the database. Try again in a minute.")
                st.stop()
            if result == "ok":
                st.session_state["user"] = username.strip()
                st.rerun()
            time.sleep(1)                                  # slows down guessing
            if result == "locked":
                st.error("Too many wrong passwords. Try again in 15 minutes.")
            else:                                          # same message: does not reveal which users exist
                st.error("Wrong user or password.")
    st.stop()
