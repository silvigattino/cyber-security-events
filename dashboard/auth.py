"""Step 17: sign-in page for the dashboard. Nothing else runs until the user signs in.

Users and password hashes are in SQL (app.DashboardUsers, sql/10 and sql/11); every attempt is
logged in app.LoginAttempts. 5 wrong passwords in a row lock the user 15 minutes.
A user created with a temporary password must choose a new one before seeing anything, and any
user can change their password from the sidebar.
The session lasts while the browser tab is open: reloading the page asks again.
"""
import time
from contextlib import closing

import streamlit as st

from dashboard.brand import title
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


def _connect():
    return db.connect("DASHBOARD_USER", "DASHBOARD_PASSWORD")


def _check(username: str, password: str) -> tuple[str, bool]:
    """(result, must_change). result: ok, bad_password, unknown_user, locked or disabled.
    Logs the attempt in SQL."""
    must_change = False
    with closing(_connect()) as conn:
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
            must_change = bool(row.must_change_password)
        locked = cur.execute("EXEC app.usp_RecordLogin ?, ?, ?", username, result, _client()).fetchone()
        conn.commit()
    if result == "bad_password" and locked and locked.is_locked:
        return "locked", False
    return result, must_change


def _change_password(username: str, current: str, new: str, repeat: str) -> str | None:
    """None if the password was changed, otherwise what is wrong."""
    if new != repeat:
        return "The new passwords do not match."
    if new == current:
        return "The new password must be different from the current one."
    problem = passwords.check_strength(new)
    if problem:
        return f"Too weak: {problem}."
    with closing(_connect()) as conn:
        cur = conn.cursor()
        row = cur.execute("EXEC app.usp_GetLogin ?", username).fetchone()
        if row is None or not passwords.verify_password(current, row.password_hash):
            return "The current password is wrong."
        cur.execute("EXEC app.usp_ChangePassword ?, ?, ?", username, passwords.hash_password(new), _client())
        conn.commit()
    return None


def _password_form(username: str, title: str, note: str | None = None) -> None:
    """Form to change the password. On success: back to the dashboard."""
    st.subheader(title)
    if note:
        st.info(note)
    with st.form("change_password", clear_on_submit=True):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password", type="password",
                            help=f"At least {passwords.MIN_LENGTH} characters, mixing 3 of: "
                                 "lowercase, uppercase, digits, symbols.")
        repeat = st.text_input("Repeat the new password", type="password")
        sent = st.form_submit_button("Change password", use_container_width=True)
    if sent:
        try:
            error = _change_password(username, current, new, repeat)
        except Exception:
            error = "Cannot reach the database. Try again in a minute."
        if error:
            st.error(error)
        else:
            st.session_state["must_change"] = False
            st.session_state["changing"] = False
            st.session_state["password_changed"] = True
            st.rerun()


def require_login() -> str:
    """Return the signed-in user, or show the sign-in (or change-password) form and stop the page."""
    user = st.session_state.get("user")
    if user:
        with st.sidebar:
            st.caption(f"Signed in as **{user}**")
            if not st.session_state.get("must_change"):
                if st.button("Change password"):
                    st.session_state["changing"] = True
            if st.button("Sign out"):
                st.session_state.clear()
                st.rerun()
        if st.session_state.pop("password_changed", False):
            st.toast("Password changed.", icon="✅")
        if st.session_state.get("must_change") or st.session_state.get("changing"):
            _, middle, _ = st.columns([1, 1.4, 1])
            with middle:
                if st.session_state.get("must_change"):
                    _password_form(user, "Choose your password",
                                   "You signed in with a temporary password. Choose your own to continue.")
                else:
                    _password_form(user, "Change password")
                    if st.button("Cancel"):
                        st.session_state["changing"] = False
                        st.rerun()
            st.stop()
        return user

    _, middle, _ = st.columns([1, 1.4, 1])
    with middle:
        title("Intrusion detection")
        with st.form("sign_in"):
            username = st.text_input("User", max_chars=50)
            password = st.text_input("Password", type="password")
            sent = st.form_submit_button("Sign in", use_container_width=True)
        if sent and username.strip() and password:
            try:
                result, must_change = _check(username.strip(), password)
            except Exception:
                st.error("Cannot reach the database. Try again in a minute.")
                st.stop()
            if result == "ok":
                st.session_state["user"] = username.strip()
                st.session_state["must_change"] = must_change
                st.rerun()
            time.sleep(1)                                  # slows down guessing
            if result == "locked":
                st.error("Too many wrong passwords. Try again in 15 minutes.")
            else:                                          # same message: does not reveal which users exist
                st.error("Wrong user or password.")
    st.stop()
