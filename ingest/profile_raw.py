"""Profile every column of raw.op_general_payments and compare the file with the data dictionary.

Usage:  python ingest/profile_raw.py [--db ../data/warehouse/open_payments.duckdb]

Writes:
  governance/profile_general_payments.csv  one row per column: fill rate, distinct values, text lengths,
                                           most common values (NOT shown for person-level columns)
  governance/dictionary_vs_file.csv        columns in the file but not the dictionary, and the reverse
Raw columns are text, so lengths are measured on the text exactly as delivered.
"""
import argparse
import csv
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
GOV = REPO / "governance"
DICTIONARY = GOV / "data_dictionary_general_payments.csv"
# Columns about an identifiable person: profile them, but never print their values. Free text is in the
# list too: it can name a person (ISS-011), and no rule can say in advance which values are safe.
PERSONAL_GROUPS = {"recipient: person", "recipient: address", "free text"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--out-dir", default=str(GOV), help="where the two CSV reports are written")
    args = ap.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(args.db, read_only=True)
    con.execute("SET memory_limit='3GB'")

    with open(DICTIONARY, newline="", encoding="utf-8") as f:
        dictionary = {r["column_name"]: r for r in csv.DictReader(f)}
    file_cols = [r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema='raw' "
        "AND table_name='op_general_payments' AND column_name NOT LIKE '\\_%' ESCAPE '\\' ORDER BY ordinal_position").fetchall()]

    # 1. dictionary vs file: the documentation must describe the file we actually have
    with open(out_dir / "dictionary_vs_file.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["column_name", "finding"])
        for c in file_cols:
            if c not in dictionary:
                w.writerow([c, "in file, missing from dictionary"])
        for c in dictionary:
            if c not in file_cols:
                w.writerow([c, "in dictionary, missing from file"])
    print(f"file has {len(file_cols)} columns, dictionary has {len(dictionary)}")

    # 2. one pass for counts and lengths of every column
    total = con.execute("SELECT count(*) FROM raw.op_general_payments").fetchone()[0]
    parts = []
    for c in file_cols:
        q = f'"{c}"'
        parts.append(f"count({q}) FILTER (WHERE trim({q}) <> '')")
        parts.append(f"approx_count_distinct({q})")
        parts.append(f"min(length({q}))")
        parts.append(f"max(length({q}))")
    stats = con.execute(f"SELECT {', '.join(parts)} FROM raw.op_general_payments").fetchone()

    rows = []
    for i, c in enumerate(file_cols):
        filled, distinct, min_len, max_len = stats[4 * i: 4 * i + 4]
        group = dictionary.get(c, {}).get("group", "")
        if group in PERSONAL_GROUPS:
            top = "(withheld: personal column)"
        else:
            top = " | ".join(f"{v} ({n:,})" for v, n in con.execute(
                f'SELECT "{c}", count(*) n FROM raw.op_general_payments WHERE trim("{c}") <> \'\' '
                f'GROUP BY 1 ORDER BY n DESC LIMIT {args.top}').fetchall())
        cms_max = dictionary.get(c, {}).get("cms_max_length", "")
        rows.append({
            "column_name": c, "group": group, "rows": total, "filled": filled,
            "fill_pct": round(100 * filled / total, 2) if total else 0,
            "approx_distinct": distinct, "min_len": min_len, "max_len": max_len, "cms_max_length": cms_max,
            "longer_than_cms_max": bool(cms_max and max_len and int(max_len) > int(cms_max)),
            "top_values": top,
        })
    with open(out_dir / "profile_general_payments.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"profiled {len(rows)} columns over {total:,} rows -> {out_dir / 'profile_general_payments.csv'}")


if __name__ == "__main__":
    main()
