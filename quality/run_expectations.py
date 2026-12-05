"""Great Expectations suite for the staging tables: measure data quality by dimension.

Usage:  python quality/run_expectations.py [--db ../data/warehouse/open_payments.duckdb]

dbt tests are the gate (the build stops on a broken contract). This suite is the MEASUREMENT: for each
check it records how many rows were tested and what share failed, tagged with a quality dimension.
quality/scorecard.py turns the result into governance/quality_scorecard.csv.

Checks run inside DuckDB through SQLAlchemy (duckdb-engine), so 16 M rows never enter Python.
Only counts are written out: GX's sample of failing values is dropped, because for columns such as
recipient_npi that sample would be personal data.
"""
import argparse
import datetime as dt
import json
from pathlib import Path

import great_expectations as gx
import great_expectations.expectations as gxe
from great_expectations.execution_engine import SqlAlchemyExecutionEngine

# GX 1.25 + duckdb-engine: GX closes the connection BEFORE reading the rows (execute_query returns the
# cursor from inside a `with get_connection()` block). Most drivers buffer rows so this works; DuckDB's
# cursor is emptied on close, so every metric came back as [] ("list index out of range") and all checks
# "failed". Patch: read the rows into memory while the connection is still open. Results are aggregates
# (counts), so buffering costs nothing.
_execute = SqlAlchemyExecutionEngine._execute_query_with_recovery      # a staticmethod: (connection, query)


def _execute_buffered(connection, query):
    return _execute(connection, query).freeze()()


SqlAlchemyExecutionEngine._execute_query_with_recovery = staticmethod(_execute_buffered)

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "governance" / "quality_results.json"
SUITE_DIR = REPO / "quality" / "suites"

US_STATES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY",
             "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND",
             "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
             "DC", "PR", "VI", "GU", "AS", "MP", "AA", "AE", "AP"]   # + DC, territories, military post codes
FORMS = ["In-kind items and services", "Cash or cash equivalent", "Stock", "Stock option",
         "Stock, stock option, or any other ownership interest", "Dividend, profit or other return on investment"]
YEAR_START, YEAR_END = dt.date(2025, 1, 1), dt.date(2025, 12, 31)


def m(dimension: str, why: str) -> dict:
    return {"dimension": dimension, "why": why}


def payments_suite() -> list:
    return [
        # completeness
        gxe.ExpectColumnValuesToNotBeNull(column="record_id", meta=m("completeness", "primary key")),
        gxe.ExpectColumnValuesToNotBeNull(column="amount_usd", meta=m("completeness", "every record has a value")),
        gxe.ExpectColumnValuesToNotBeNull(column="payment_date", meta=m("completeness", "every record has a date")),
        gxe.ExpectColumnValuesToNotBeNull(column="payer_id", meta=m("completeness", "every record has a payer")),
        gxe.ExpectColumnValuesToNotBeNull(column="recipient_npi", mostly=0.99,
                                          meta=m("completeness", "NPI is the join key to the registry; teaching hospitals have none (ISS-012)")),
        gxe.ExpectColumnValuesToNotBeNull(column="recipient_state", mostly=0.99,
                                          meta=m("completeness", "state for US recipients; foreign addresses have none")),
        # validity
        gxe.ExpectColumnValuesToBeBetween(column="amount_usd", min_value=0.01, max_value=1_000_000_000,
                                          meta=m("validity", "positive, below a sanity ceiling")),
        gxe.ExpectColumnValuesToBeBetween(column="payment_date", min_value=YEAR_START, max_value=YEAR_END,
                                          meta=m("validity", "inside program year 2025")),
        gxe.ExpectColumnValuesToBeInSet(column="change_type", value_set=["NEW", "ADD"],
                                        meta=m("validity", "reviewed spellings (ISS-001)")),
        gxe.ExpectColumnValuesToBeInSet(column="recipient_type",
                                        value_set=["physician", "non_physician_practitioner", "teaching_hospital"],
                                        meta=m("validity", "three covered recipient types")),
        gxe.ExpectColumnValuesToBeInSet(column="recipient_state", value_set=US_STATES,
                                        meta=m("validity", "US state, DC, territory or military code")),
        gxe.ExpectColumnValueLengthsToEqual(column="recipient_zip5", value=5, mostly=0.999,
                                            meta=m("validity", "5-digit ZIP")),
        gxe.ExpectColumnValueLengthsToEqual(column="recipient_npi", value=10, meta=m("validity", "NPIs are 10 digits")),
        gxe.ExpectColumnValuesToBeInSet(column="payment_form", value_set=FORMS, meta=m("validity", "CMS form list")),
        # uniqueness
        gxe.ExpectColumnValuesToBeUnique(column="record_id", meta=m("uniqueness", "one row per record")),
        # consistency
        gxe.ExpectColumnValuesToBeInSet(column="program_year", value_set=[2025],
                                        meta=m("consistency", "file is PY2025 only")),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="publication_date", column_B="payment_date",
                                                    meta=m("consistency", "published after it was paid")),
        # timeliness
        gxe.ExpectColumnValuesToBeBetween(column="publication_date", min_value=dt.date(2026, 6, 30),
                                          max_value=dt.date(2026, 6, 30),
                                          meta=m("timeliness", "all records in the 30 June 2026 publication")),
    ]


def nppes_suite() -> list:
    return [
        gxe.ExpectColumnValuesToNotBeNull(column="npi", meta=m("completeness", "primary key")),
        gxe.ExpectColumnValuesToBeUnique(column="npi", meta=m("uniqueness", "one row per NPI")),
        gxe.ExpectColumnValueLengthsToEqual(column="npi", value=10, meta=m("validity", "NPIs are 10 digits")),
        gxe.ExpectColumnValuesToBeInSet(column="entity_type", value_set=["individual", "organisation"],
                                        meta=m("validity", "1 = individual, 2 = organisation")),
        gxe.ExpectColumnValuesToNotBeNull(column="entity_type", mostly=0.95,
                                          meta=m("completeness", "blank only for deactivated NPIs")),
        gxe.ExpectColumnValuesToBeInSet(column="practice_state", value_set=US_STATES, mostly=0.99,
                                        meta=m("validity", "US practice location")),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="last_update_date", column_B="enumeration_date",
                                                    or_equal=True, ignore_row_if="either_value_is_missing",
                                                    meta=m("consistency", "updated on or after the NPI was issued")),
        gxe.ExpectColumnValuesToBeBetween(column="last_update_date", max_value=dt.date(2026, 11, 30),
                                          meta=m("timeliness", "no update dated after the November 2026 file")),
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
    args = ap.parse_args()
    db = Path(args.db).resolve().as_posix()

    context = gx.get_context(mode="ephemeral")                      # nothing written: config lives in this file
    ds = context.data_sources.add_sql(name="warehouse",
                                      connection_string=f"duckdb:///{db}?access_mode=read_only&memory_limit=2GB")
    SUITE_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for table, expectations in [("stg_general_payments", payments_suite()), ("stg_nppes_providers", nppes_suite())]:
        # a query asset, not a table asset: with DuckDB, GX drops schema_name from the SQL it writes
        batch = ds.add_query_asset(name=table, query=f"SELECT * FROM staging.{table}") \
                  .add_batch_definition_whole_table("whole_table")
        suite = context.suites.add(gx.ExpectationSuite(name=table))
        for e in expectations:
            suite.add_expectation(e)
        (SUITE_DIR / f"{table}.json").write_text(json.dumps(suite.to_json_dict(), indent=2, default=str), encoding="utf-8")
        vd = context.validation_definitions.add(gx.ValidationDefinition(name=f"validate_{table}", data=batch, suite=suite))
        run = vd.run(result_format="SUMMARY")
        for r in run.results:
            cfg, res = r.expectation_config, r.result
            results.append({
                "table": f"staging.{table}",
                "expectation": cfg.type,
                "column": cfg.kwargs.get("column") or f"{cfg.kwargs.get('column_A')} > {cfg.kwargs.get('column_B')}",
                "dimension": cfg.meta.get("dimension"),
                "why": cfg.meta.get("why"),
                "mostly": cfg.kwargs.get("mostly", 1.0),
                "success": r.success,
                "rows_checked": res.get("element_count"),
                "missing": res.get("missing_count"),
                "failing": res.get("unexpected_count"),
                "failing_pct": res.get("unexpected_percent"),
                "observed": res.get("observed_value"),          # set only by aggregate expectations
            })
        print(f"{table}: {sum(r.success for r in run.results)}/{len(run.results)} expectations met", flush=True)
    OUT.write_text(json.dumps({"run_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                               "great_expectations": gx.__version__, "results": results}, indent=2, default=str),
                   encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
