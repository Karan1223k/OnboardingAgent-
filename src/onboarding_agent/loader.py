"""Load approved data into the platform's database (SQLite here: one file, no server).

All or nothing: the client's rows are replaced inside one transaction, so a failure halfway leaves the
database exactly as it was. Only data that passed validation (or whose gaps a human accepted) is loaded.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from onboarding_agent.common import load_schema


def load(client: str, tables: dict[str, pd.DataFrame], db: Path, validation_passed: bool) -> dict:
    if not validation_passed:
        raise ValueError("refusing to load: the data did not pass validation")
    schema = load_schema()
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    counts = {}
    try:
        with con:  # one transaction: commit on success, roll back on any error
            for t, spec in schema["tables"].items():
                cols = list(spec["fields"])
                con.execute(f'CREATE TABLE IF NOT EXISTS {t} (client_id TEXT, {", ".join(c + " TEXT" for c in cols)})')
                con.execute(f"DELETE FROM {t} WHERE client_id = ?", (client,))
                rows = [(client, *r) for r in tables[t][cols].itertuples(index=False, name=None)]
                con.executemany(f"INSERT INTO {t} VALUES ({', '.join('?' * (len(cols) + 1))})", rows)
                counts[t] = len(rows)
    finally:
        con.close()
    return counts
