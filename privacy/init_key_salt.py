"""Create the secret salt for recipient pseudonyms, once, inside the warehouse (restricted._key_salt).

Usage:  python privacy/init_key_salt.py [--db ../data/warehouse/open_payments.duckdb]

The salt is random (secrets.token_hex), never printed, never in git, never in compiled SQL: the dbt model
restricted.recipient_key_map joins to this table instead of templating the value into its SQL.
Running the script again keeps the existing salt, so recipient keys stay stable across rebuilds.
Rotating the salt (deleting the table) deliberately breaks every key: do it only if keys may have leaked.
"""
import argparse
import secrets
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent

ap = argparse.ArgumentParser()
ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
con = duckdb.connect(ap.parse_args().db)
con.execute("CREATE SCHEMA IF NOT EXISTS restricted")
con.execute("CREATE TABLE IF NOT EXISTS restricted._key_salt (salt VARCHAR NOT NULL, created_at_utc TIMESTAMP)")
if con.execute("SELECT count(*) FROM restricted._key_salt").fetchone()[0] == 0:
    con.execute("INSERT INTO restricted._key_salt VALUES (?, now() AT TIME ZONE 'UTC')", [secrets.token_hex(32)])
    print("created a new salt in restricted._key_salt")
else:
    print("salt already exists: kept (recipient keys stay stable)")
