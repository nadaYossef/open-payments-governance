"""Accuracy: how far do the payment records agree with the NPI registry? (reads marts.rpt_npi_validation)

Usage:  python quality/accuracy_checks.py

Writes governance/accuracy_results.json in the same shape as the Great Expectations results, so
quality/scorecard.py treats both the same way. Each check is counted twice: per distinct NPI and per
payment record (a wrong NPI on 500 records matters more than one on a single record).
"""
import argparse
import datetime as dt
import json
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "governance" / "accuracy_results.json"

# check column -> (what it means, threshold: share of rows that must pass). Thresholds are business
# judgements: an NPI must be valid; names and states may legitimately differ (people move, marry,
# report a different practice), so lower bars there flag drift without failing on normal life.
CHECKS = {
    "check_digit_ok": ("NPI passes the CMS check digit", 1.0),
    "in_registry": ("NPI exists in NPPES", 0.9999),
    "registry_details_published": ("registry publishes the NPI's details (not a redacted deactivated row)", 0.99),
    "registered_as_individual": ("NPI belongs to a person, not an organisation", 0.999),
    "issued_before_first_payment": ("NPI issued on or before the first payment", 0.999),
    "active_at_last_payment": ("NPI not deactivated at the last payment", 0.999),
    "state_agrees": ("reported state = registry practice state", 0.80),
    "last_name_agrees": ("reported last name = registry last name", 0.95),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
    con = duckdb.connect(ap.parse_args().db, read_only=True)
    results = []
    for col, (why, mostly) in CHECKS.items():
        # individuals only: teaching hospitals have no NPI in this file
        # NULL = could not be checked (NPI not in the registry, or its details redacted): counted as
        # "missing", and the failing share is taken over the rows that COULD be checked
        npis, npi_unknown, npi_fail, recs, rec_unknown, rec_fail = con.execute(f"""
            SELECT count(*), count(*) FILTER (WHERE {col} IS NULL), count(*) FILTER (WHERE NOT {col}),
                   sum(records), sum(records) FILTER (WHERE {col} IS NULL), sum(records) FILTER (WHERE NOT {col})
            FROM marts.rpt_npi_validation""").fetchone()
        for unit, total, unknown, failing in (("distinct NPIs", npis, npi_unknown, npi_fail),
                                              ("payment records", recs, rec_unknown or 0, rec_fail or 0)):
            checked = total - unknown
            pct = 100 * failing / checked if checked else 0
            results.append({
                "table": "marts.rpt_npi_validation", "expectation": f"accuracy: {col}", "column": unit,
                "dimension": "accuracy", "why": why, "mostly": mostly, "success": pct <= 100 * (1 - mostly) + 1e-9,
                "rows_checked": int(total), "missing": int(unknown), "failing": int(failing), "failing_pct": pct,
                "observed": None,
            })
            print(f"{col:<28} {unit:<16} {failing:>9,} of {checked:>11,} checkable fail ({pct:.4f}%), {unknown:,} unknown")
    OUT.write_text(json.dumps({"run_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                               "results": results}, indent=2), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
