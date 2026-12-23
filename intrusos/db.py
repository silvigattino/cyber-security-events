"""Step 9: connection to SQL Server (database IncidentsDB), straight with pyodbc.

Connection settings come from the .env file (never from the code), like in the churn project:
    DB_SERVER=localhost,1433   DB_NAME=IncidentsDB   DB_USER=worker_IncidentsDB   DB_PASSWORD=...
(No SQLAlchemy: on this PC, Windows Smart App Control blocks its compiled DLLs.)
"""
import os

import pandas as pd
from dotenv import load_dotenv

from . import secrets
from .config import ROOT


def connect(user_var: str = "DB_USER", password_var: str = "DB_PASSWORD"):
    """Open a connection to IncidentsDB. Changes are saved only with conn.commit().

    The worker uses DB_USER / DB_PASSWORD (read + insert); the dashboard passes
    DASHBOARD_USER / DASHBOARD_PASSWORD (read only)."""
    import pyodbc
    load_dotenv(ROOT / ".env")
    secrets.load()                           # step 18: passwords from Azure Key Vault, if configured
    return pyodbc.connect(
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={os.getenv('DB_SERVER', 'localhost,1433')};"
        f"DATABASE={os.getenv('DB_NAME', 'IncidentsDB')};"
        f"UID={os.environ[user_var]};"
        f"PWD={os.environ[password_var]};"
        "TrustServerCertificate=yes;",
        timeout=10,
    )


def read_sql(conn, sql: str, params: tuple = ()) -> pd.DataFrame:
    """Run a SELECT and return a DataFrame."""
    cur = conn.cursor()
    cur.execute(sql, params)
    columns = [c[0] for c in cur.description]
    return pd.DataFrame.from_records([tuple(r) for r in cur.fetchall()], columns=columns)


def insert_df(conn, df: pd.DataFrame, table: str, chunk: int = 20_000) -> None:
    """INSERT every row of df into table (columns with the same names). NaN goes in as NULL."""
    if df.empty:
        return
    cols = ", ".join(df.columns)
    marks = ", ".join("?" * len(df.columns))
    sql = f"INSERT INTO {table} ({cols}) VALUES ({marks})"
    rows = list(df.astype(object).where(df.notna(), None).itertuples(index=False, name=None))
    cur = conn.cursor()
    try:
        cur.fast_executemany = True          # pyodbc sends thousands of rows per round trip
    except AttributeError:
        pass                                 # other drivers (tests with SQLite)
    for i in range(0, len(rows), chunk):
        cur.executemany(sql, rows[i:i + chunk])
