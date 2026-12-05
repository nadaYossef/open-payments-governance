"""Load the downloaded source files into the raw layer of the DuckDB warehouse.

Usage:  python ingest/load_raw.py [--raw ../data/raw] [--db ../data/warehouse/open_payments.duckdb]

Rules for the raw layer:
- Every column is loaded as TEXT, exactly as delivered. No trimming, typing or fixing here:
  that happens in dbt staging models, where every rule is visible and tested.
- Every row carries _source_file and _load_id, so any number can be traced back to one file version.
- NPPES is loaded with only the columns the project needs (data minimisation). The column list
  below IS the decision record: anything not listed is left out on purpose.
Each load appends one row to raw._load_log (file, rows, columns, sha256 from the source register).
"""
import argparse
import csv
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
REGISTER = REPO / "governance" / "source_register.csv"

OP_ZIP = "PGYR2025_P06302026_06032026.zip"
NPPES_ZIP = "NPPES_Data_Dissemination_November_2026_V2.zip"

# NPPES columns kept, and why. Everything else (~300 columns: other identifiers, mailing addresses,
# authorised-official contact details, phone/fax numbers) is not needed to verify a payment recipient.
NPPES_KEEP = {
    "NPI": "join key to Open Payments",
    "Entity Type Code": "1 = individual, 2 = organisation; payments go to individuals",
    "Provider Last Name (Legal Name)": "name agreement check / matching records without NPI",
    "Provider First Name": "name agreement check / matching",
    "Provider Middle Name": "matching",
    "Provider Name Suffix Text": "matching",
    "Provider Credential Text": "MD/DO/NP etc., compared with recipient type",
    "Provider Business Practice Location Address City Name": "matching (city)",
    "Provider Business Practice Location Address State Name": "state agreement check / matching",
    "Provider Business Practice Location Address Postal Code": "matching (ZIP)",
    "Healthcare Provider Taxonomy Code_1": "specialty agreement check",
    "Healthcare Provider Primary Taxonomy Switch_1": "marks which taxonomy is primary",
    "Provider Enumeration Date": "an NPI issued after the payment date is suspicious",
    "NPI Deactivation Date": "payments to deactivated NPIs are flagged",
    "NPI Reactivation Date": "needed to read the deactivation date correctly",
    "Last Update Date": "freshness of the registry row",
}


def sha_from_register(file_name: str, register: Path) -> str:
    """A file may only be loaded if the source register knows it: no untracked data in the warehouse."""
    with open(register, newline="", encoding="utf-8") as f:
        hits = [r["sha256"] for r in csv.DictReader(f) if r["file_name"] == file_name]
    if not hits:
        raise SystemExit(f"{file_name} is not in {register}: run download_sources.py first")
    return hits[-1]


def extract(zip_path: Path, pattern: str, dest: Path) -> Path:
    """Extract the one member whose name contains `pattern` (skipped if already extracted, same size)."""
    with zipfile.ZipFile(zip_path) as z:
        # NPPES ships each data file with a small "<name>_fileheader.csv" (column names only): skip those
        members = [m for m in z.infolist() if pattern.lower() in m.filename.lower()
                   and m.filename.lower().endswith(".csv") and "fileheader" not in m.filename.lower()]
        if len(members) != 1:
            raise SystemExit(f"{zip_path.name}: expected 1 CSV matching '{pattern}', found {[m.filename for m in members]}")
        m = members[0]
        out = dest / Path(m.filename).name
        if not (out.exists() and out.stat().st_size == m.file_size):
            print(f"extracting {m.filename} ({m.file_size / 2**30:.1f} GB)", flush=True)
            z.extract(m, dest)
            if (dest / m.filename) != out:
                (dest / m.filename).replace(out)
        return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(REPO.parent / "data" / "raw"))
    ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
    ap.add_argument("--register", default=str(REGISTER), help="source register to check files against")
    ap.add_argument("--memory-limit", default="2GB", help="DuckDB memory cap; the rest spills to disk")
    ap.add_argument("--only", choices=["payments", "nppes"], help="load one source (default: both)")
    args = ap.parse_args()
    register = Path(args.register)
    raw, db = Path(args.raw), Path(args.db)
    work = raw / "extracted"
    work.mkdir(exist_ok=True)
    db.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(db))
    # Memory cap (default 2 GB, built on an 8 GB laptop). Above the cap DuckDB spills to a temp folder
    # on disk instead of taking memory from the rest of the machine: slower, but cannot freeze the PC.
    con.execute(f"SET memory_limit='{args.memory_limit}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{(raw / 'duckdb_tmp').as_posix()}';")
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute("""CREATE TABLE IF NOT EXISTS raw._load_log (
        load_id VARCHAR, table_name VARCHAR, source_zip VARCHAR, source_sha256 VARCHAR, member_file VARCHAR,
        rows BIGINT, columns INTEGER, rejected_lines BIGINT, loaded_at_utc TIMESTAMP)""")

    def load(table: str, zip_name: str, pattern: str, select_cols: list[str] | None) -> None:
        zip_path = raw / zip_name
        sha = sha_from_register(zip_name, register)
        csv_path = extract(zip_path, pattern, work)
        load_id = str(uuid.uuid4())
        cols = "*" if select_cols is None else ", ".join(f'"{c}"' for c in select_cols)
        print(f"loading {table} from {csv_path.name}", flush=True)
        # store_rejects: lines DuckDB cannot read (invalid UTF-8, wrong field count, broken quoting) are
        # set aside in reject_errors instead of failing the load or vanishing. The count goes to the load
        # log and the lines themselves to raw._rejects, so "was the whole file clean?" has an answer.
        con.execute(f"""
            CREATE OR REPLACE TABLE raw.{table} AS
            SELECT {cols}, '{zip_name}/{csv_path.name}' AS _source_file, '{load_id}' AS _load_id
            FROM read_csv('{csv_path.as_posix()}', header=true, all_varchar=true, quote='"', escape='"',
                          sample_size=-1, store_rejects=true)""")
        rejected = con.execute("SELECT count(*) FROM reject_errors").fetchone()[0]
        con.execute(f"""CREATE TABLE IF NOT EXISTS raw._rejects AS
                        SELECT '{load_id}' AS load_id, * FROM reject_errors WHERE false""")
        con.execute(f"INSERT INTO raw._rejects SELECT '{load_id}', * FROM reject_errors")
        rows, ncols = con.execute(f"SELECT count(*), (SELECT count(*) FROM information_schema.columns "
                                  f"WHERE table_schema='raw' AND table_name='{table}') FROM raw.{table}").fetchone()
        con.execute("INSERT INTO raw._load_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [load_id, f"raw.{table}", zip_name, sha, csv_path.name, rows, ncols - 2, rejected,
                     datetime.now(timezone.utc).replace(tzinfo=None)])
        print(f"raw.{table}: {rows:,} rows, {ncols - 2} source columns, {rejected:,} lines rejected", flush=True)

    if args.only in (None, "payments"):
        load("op_general_payments", OP_ZIP, "OP_DTL_GNRL", None)
    if args.only in (None, "nppes"):
        if (raw / NPPES_ZIP).exists():
            load("nppes_providers", NPPES_ZIP, "npidata_pfile", list(NPPES_KEEP))
        else:
            print(f"{NPPES_ZIP} not downloaded yet: NPPES load skipped")
    con.close()


if __name__ == "__main__":
    main()
