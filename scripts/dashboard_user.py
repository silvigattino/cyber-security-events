"""Step 17: manage the dashboard users (app.DashboardUsers, sql/10_dashboard_login.sql).

Asks for the SQL admin login and the new password on the keyboard (nothing is shown, saved or
written to .env). Only the scrypt hash goes to SQL.

On the server (the dashboard container already has everything it needs):
    docker compose run --rm dashboard scripts/dashboard_user.py add silvi       create, or new password
    docker compose run --rm dashboard scripts/dashboard_user.py add juan --temporary
                                    temporary password: the dashboard asks for a new one at the first sign-in
    docker compose run --rm dashboard scripts/dashboard_user.py list            users, no hashes
    docker compose run --rm dashboard scripts/dashboard_user.py unlock silvi    clear a 15-minute lock
    docker compose run --rm dashboard scripts/dashboard_user.py disable silvi   stop a user signing in
"""
import argparse
import getpass
import os
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from intrusos import db, passwords


def admin_connection():
    """Connect as an admin (silvigattino). The credentials are asked, never stored."""
    os.environ["ADMIN_USER"] = input("SQL admin login [silvigattino]: ").strip() or "silvigattino"
    os.environ["ADMIN_PASSWORD"] = getpass.getpass("SQL admin password: ")
    try:
        return db.connect("ADMIN_USER", "ADMIN_PASSWORD")
    except Exception as e:
        sys.exit(f"Cannot connect as admin: {e}")
    finally:
        del os.environ["ADMIN_PASSWORD"]


def ask_new_password() -> str:
    while True:
        first = getpass.getpass("New dashboard password: ")
        problem = passwords.check_strength(first)
        if problem:
            print(f"  Too weak: {problem}.")
            continue
        if getpass.getpass("Repeat it: ") != first:
            print("  They do not match, try again.")
            continue
        return first


def main() -> None:
    ap = argparse.ArgumentParser(description="Manage dashboard users")
    ap.add_argument("action", choices=["add", "list", "unlock", "disable"])
    ap.add_argument("username", nargs="?")
    ap.add_argument("--temporary", action="store_true",
                    help="with add: the user must choose a new password at the first sign-in")
    args = ap.parse_args()
    if args.action != "list" and not args.username:
        ap.error(f"{args.action} needs a username")

    with closing(admin_connection()) as conn:
        password_hash = passwords.hash_password(ask_new_password()) if args.action == "add" else None
        cur = conn.cursor()
        if args.action == "add":
            cur.execute("EXEC app.usp_SetDashboardUser ?, ?, ?", args.username, password_hash, int(args.temporary))
            print(f"User '{args.username}' saved (password changed, unlocked, active"
                  + (", must change it at the first sign-in)." if args.temporary else ")."))
        elif args.action == "unlock":
            cur.execute("UPDATE app.DashboardUsers SET failed_count = 0, locked_until = NULL WHERE username = ?",
                        args.username)
            print("Unlocked." if cur.rowcount else "No such user.")
        elif args.action == "disable":
            cur.execute("UPDATE app.DashboardUsers SET is_active = 0 WHERE username = ?", args.username)
            print("Disabled (run 'add' to enable it again with a new password)." if cur.rowcount else "No such user.")
        else:
            users = db.read_sql(conn, "SELECT username, is_active, must_change_password, failed_count, locked_until, last_login_at "
                                      "FROM app.DashboardUsers ORDER BY username")
            print(users.to_string(index=False) if not users.empty else "No users yet.")
        conn.commit()


if __name__ == "__main__":
    main()
