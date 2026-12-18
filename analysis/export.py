"""Write each study table in data/gricean.db to its own CSV in data/, unchanged.

Run from the repo root: .venv/bin/python analysis/export.py
Filtering (finished sessions only) and computed measures belong to later analysis.
"""

import sqlite3
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"
TABLES = ["sessions", "conversations", "ratings", "messages", "candidates", "judge_calls"]

with sqlite3.connect(DATA / "gricean.db") as db:
    for table in TABLES:
        frame = pd.read_sql_query(f"SELECT * FROM {table} ORDER BY rowid", db)
        frame.to_csv(DATA / f"{table}.csv", index=False)
        print(f"{table}: {len(frame)} rows")
