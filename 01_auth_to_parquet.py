"""Convert LANL auth.txt.gz to Parquet, keeping only real user logins.

Reads the gzip in chunks (no decompression to disk). Reading the whole
file also verifies the download: a truncated file raises an EOF error.
"""
import gzip, time
from pathlib import Path
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

DATA = Path(r"C:\Projects\AI Projects\7. Intrusos en la red\data")
SRC = DATA / "auth.txt.gz"
OUT = DATA / "auth_users.parquet"

COLS = ["time", "src_user", "dst_user", "src_comp", "dst_comp",
        "auth_type", "logon_type", "orientation", "success"]
CHUNK = 5_000_000  # rows per chunk, keeps RAM low

writer = None
total = kept = 0
t0 = time.time()

with gzip.open(SRC, "rt") as f:
    for chunk in pd.read_csv(f, names=COLS, chunksize=CHUNK, dtype=str):
        total += len(chunk)
        # Keep real users only: drop machine accounts (C...$) and ANONYMOUS
        u = chunk["src_user"].str.split("@").str[0]
        mask = ~u.str.endswith("$") & ~u.str.startswith("ANONYMOUS")
        chunk = chunk[mask].copy()
        chunk["time"] = chunk["time"].astype("int32")  # seconds since start
        chunk["success"] = chunk["success"] == "Success"
        kept += len(chunk)

        table = pa.Table.from_pandas(chunk, preserve_index=False)
        if writer is None:
            writer = pq.ParquetWriter(OUT, table.schema, compression="snappy")
        writer.write_table(table)

        day = chunk["time"].max() / 86400 if len(chunk) else 0
        print(f"{total:>13,} read | {kept:>13,} users | day {day:5.1f} | {time.time()-t0:6.0f}s")

if writer:
    writer.close()
print(f"\nOK. {total:,} lines total, {kept:,} user logins. Last day: {day:.1f}")