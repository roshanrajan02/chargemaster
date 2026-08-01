"""Safe access to the Parquet corpus while the pipeline is still writing to it.

A Parquet file is only readable once its footer is written. Selecting by mtime is
unreliable -- a large file can take minutes to write -- so validate by actually
reading the footer and skip anything incomplete.
"""

from __future__ import annotations

import glob
import os

import duckdb
import pyarrow.parquet as pq

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PQ_DIR = os.path.join(BASE, "data", "parquet")


def settled(pattern: str | None = None) -> list[str]:
    """Parquet files with a valid footer, i.e. finished writing."""
    out = []
    for f in sorted(glob.glob(pattern or os.path.join(PQ_DIR, "*.parquet"))):
        try:
            pq.ParquetFile(f).metadata          # reads footer only
            out.append(f)
        except Exception:
            continue                            # still being written
    return out


def connect(files: list[str] | None = None) -> tuple[duckdb.DuckDBPyConnection, str]:
    """Return (connection, table_expr) where table_expr is a read_parquet(...) call."""
    files = files if files is not None else settled()
    if not files:
        raise RuntimeError("no settled parquet files")
    lst = "['" + "','".join(files) + "']"
    return duckdb.connect(), f"read_parquet({lst})"


if __name__ == "__main__":
    files = settled()
    all_files = glob.glob(os.path.join(PQ_DIR, "*.parquet"))
    print(f"{len(files)} settled / {len(all_files)} total")
    con, tbl = connect(files)
    r = con.execute(f"""select count(*), count(distinct hospital_name),
                        count(distinct state), count(distinct payer_name)
                        from {tbl}""").fetchone()
    print(f"{r[0]:,} rows | {r[1]} hospitals | {r[2]} states | {r[3]} payer strings")
