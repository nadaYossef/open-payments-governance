"""Suggest NPIs for payments to individuals reported WITHOUT one (ISS-012), with Splink, and measure how good
the suggestions are before anyone relies on them.

Usage:  python matching/match_missing_npi.py [--db ../data/warehouse/open_payments.duckdb] [--eval-size 5000]

1. Recipients = distinct (first name, last name, city, state, ZIP5) among physician/NPP payments.
   Two groups: the ones with NO NPI (to match), and an EVALUATION sample whose NPI is known but hidden.
2. Candidates = individuals in NPPES with a published name.
3. Splink (Fellegi-Sunter) learns how much each agreeing field is worth, then scores candidate pairs.
4. The evaluation group shows precision and recall at each threshold, so the threshold is chosen from
   evidence, not taste.
5. Suggestions for the no-NPI group go to governance.npi_match_suggestions for a data steward to accept;
   nothing is written back into the payment data automatically.

Names are used for matching inside DuckDB only; the outputs hold record ids, NPIs and scores.
"""
import argparse
import json
from pathlib import Path

import duckdb
import splink.comparison_library as cl
from splink import Linker, SettingsCreator, block_on
from splink.backends.duckdb import DuckDBAPI

REPO = Path(__file__).resolve().parent.parent
SUMMARY = REPO / "governance" / "npi_matching_evaluation.json"
SUGGEST_AT = 0.99          # chosen from the evaluation: 0.95 gave 77.5% precision, 0.99 gave 99.7% (recall 57%)

NORM = "nullif(regexp_replace(upper(trim({c})), '[^A-Z ]', '', 'g'), '')"   # SMITH-JONES -> SMITHJONES


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
    ap.add_argument("--eval-size", type=int, default=5000)
    ap.add_argument("--no-first-name-rule", action="store_true", help="score with the model alone (for comparison)")
    args = ap.parse_args()
    db = Path(args.db).resolve().as_posix()

    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'; SET preserve_insertion_order=false; SET threads=2")
    con.execute(f"ATTACH '{db}' AS wh (READ_ONLY)")

    # recipients: one row per distinct name + address, with the records it covers
    con.execute(f"""
        CREATE TABLE all_recipients AS
        SELECT {NORM.format(c='recipient_first_name')} AS first_name,
               {NORM.format(c='recipient_last_name')}  AS last_name,
               {NORM.format(c='recipient_city')}       AS city,
               recipient_state AS state, recipient_zip5 AS zip5,
               list(record_id) AS record_ids,
               max(recipient_npi) AS known_npi,                         -- NULL only if every record lacks it
               count(DISTINCT recipient_npi) AS npi_variants,
               list(record_id) FILTER (WHERE recipient_npi IS NULL) AS missing_record_ids
        FROM wh.staging.stg_general_payments
        WHERE recipient_type IN ('physician', 'non_physician_practitioner')
        GROUP BY ALL
    """)
    con.execute(f"""
        CREATE TABLE left_side AS
        SELECT 'L' || row_number() OVER (ORDER BY role, first_name, last_name, city, state, zip5) AS unique_id, *
        FROM (
            SELECT *, 'missing' AS role FROM all_recipients WHERE known_npi IS NULL
            UNION ALL
            -- evaluation sample: deterministic (ordered by a hash), so every run tests the same recipients
            SELECT * FROM (SELECT *, 'evaluation' AS role FROM all_recipients
                           WHERE known_npi IS NOT NULL AND npi_variants = 1 AND last_name IS NOT NULL
                           ORDER BY md5(concat_ws('|', first_name, last_name, city, state, zip5))
                           LIMIT {args.eval_size})
        )
    """)
    con.execute(f"""
        CREATE TABLE right_side AS
        SELECT npi AS unique_id,
               {NORM.format(c='first_name')} AS first_name, {NORM.format(c='last_name')} AS last_name,
               {NORM.format(c='practice_city')} AS city, practice_state AS state, practice_zip5 AS zip5
        FROM wh.staging.stg_nppes_providers
        WHERE entity_type = 'individual' AND last_name IS NOT NULL
    """)
    n_missing, n_eval, n_records_missing = con.execute("""
        SELECT count(*) FILTER (WHERE role = 'missing'), count(*) FILTER (WHERE role = 'evaluation'),
               sum(len(record_ids)) FILTER (WHERE role = 'missing') FROM left_side""").fetchone()
    print(f"to match: {n_missing:,} recipients ({n_records_missing:,} records) + {n_eval:,} evaluation recipients; "
          f"candidates: {con.execute('SELECT count(*) FROM right_side').fetchone()[0]:,}", flush=True)

    cols = "unique_id, first_name, last_name, city, state, zip5"
    con.execute(f"CREATE VIEW l AS SELECT {cols} FROM left_side")
    con.execute(f"CREATE VIEW r AS SELECT {cols} FROM right_side")
    db_api = DuckDBAPI(connection=con)
    settings = SettingsCreator(
        link_type="link_only",
        unique_id_column_name="unique_id",
        comparisons=[
            cl.JaroWinklerAtThresholds("first_name", [0.92, 0.80]),
            cl.JaroWinklerAtThresholds("last_name", [0.95, 0.88]),
            cl.ExactMatch("city"),
            cl.ExactMatch("state"),
            cl.ExactMatch("zip5"),
        ],
        # pairs are only scored if they share one of these: keeps 5 k x 7.5 M from becoming 37 billion pairs
        blocking_rules_to_generate_predictions=[
            block_on("last_name", "zip5"),
            block_on("last_name", "first_name", "state"),
            block_on("first_name", "zip5"),
        ],
    )
    linker = Linker([db_api.register("l", dataset_display_name="payments"),
                     db_api.register("r", dataset_display_name="nppes")], settings)
    linker.training.estimate_probability_two_random_records_match(
        [block_on("first_name", "last_name", "zip5")], recall=0.8)
    linker.training.estimate_u_using_random_sampling(max_pairs=2_000_000, seed=42)
    linker.training.estimate_parameters_using_expectation_maximisation(block_on("last_name", "zip5"))
    linker.training.estimate_parameters_using_expectation_maximisation(block_on("first_name", "city"))
    pred = linker.inference.predict(threshold_match_probability=0.5)

    # orient each pair (payments side, nppes side) and keep the best candidate per payments recipient.
    # Business rule on top of the model: the first name must agree (Jaro-Winkler >= 0.92). The evaluation
    # showed every confident-but-wrong match was a person with the same surname AND practice address but a
    # different first name (spouses, siblings, partners): the model alone scores them as near-certain.
    con.execute(f"""
        CREATE TABLE best AS
        WITH o AS (
            SELECT CASE WHEN source_dataset_l = 'payments' THEN unique_id_l ELSE unique_id_r END AS left_id,
                   CASE WHEN source_dataset_l = 'payments' THEN unique_id_r ELSE unique_id_l END AS npi,
                   match_probability, match_weight
            FROM {pred.physical_name}
        )
        SELECT o.* FROM o
        JOIN left_side l ON l.unique_id = o.left_id
        JOIN right_side r ON r.unique_id = o.npi
        WHERE {"" if args.no_first_name_rule else "jaro_winkler_similarity(l.first_name, r.first_name) >= 0.92 AND"} TRUE
        QUALIFY row_number() OVER (PARTITION BY o.left_id ORDER BY o.match_weight DESC, o.npi) = 1
    """)

    # evaluation: hidden NPIs vs the best suggestion, at several thresholds
    evaluation = []
    for t in (0.5, 0.8, 0.9, 0.95, 0.99):
        suggested, correct = con.execute(f"""
            SELECT count(*), count(*) FILTER (WHERE b.npi = s.known_npi)
            FROM left_side s JOIN best b ON b.left_id = s.unique_id
            WHERE s.role = 'evaluation' AND b.match_probability >= {t}""").fetchone()
        evaluation.append({"threshold": t, "suggested": suggested, "correct": correct,
                           "precision_pct": round(100 * correct / suggested, 2) if suggested else None,
                           "recall_pct": round(100 * correct / n_eval, 2)})
        print(f"  threshold {t}: {suggested:,} suggested, {correct:,} correct -> precision "
              f"{evaluation[-1]['precision_pct']}%, recall {evaluation[-1]['recall_pct']}%", flush=True)

    found, found_records = con.execute(f"""
        SELECT count(*), sum(len(s.record_ids)) FROM left_side s JOIN best b ON b.left_id = s.unique_id
        WHERE s.role = 'missing' AND b.match_probability >= {SUGGEST_AT}""").fetchone()
    print(f"model suggestions at >= {SUGGEST_AT}: {found:,} of {n_missing:,} no-NPI recipients "
          f"({found_records or 0:,} of {n_records_missing:,} records)", flush=True)

    # what do the wrong evaluation matches at the chosen threshold have in common?
    wrong = con.execute(f"""
        SELECT count(*),
               round(100 * avg((l.first_name = r.first_name)::int), 1), round(100 * avg((l.last_name = r.last_name)::int), 1),
               round(100 * avg((l.city = r.city)::int), 1), round(100 * avg((l.state = r.state)::int), 1),
               round(100 * avg((l.zip5 = r.zip5)::int), 1),
               round(100 * avg((r2.unique_id IS NOT NULL)::int), 1)
        FROM left_side l JOIN best b ON b.left_id = l.unique_id JOIN right_side r ON r.unique_id = b.npi
        LEFT JOIN right_side r2 ON r2.unique_id = l.known_npi
        WHERE l.role = 'evaluation' AND b.npi <> l.known_npi
          AND b.match_probability >= {SUGGEST_AT}""").fetchone()
    diagnostic = dict(zip(["wrong_pairs", "first_name_equal_pct", "last_name_equal_pct", "city_equal_pct",
                           "state_equal_pct", "zip5_equal_pct", "true_npi_is_a_candidate_pct"], wrong))
    print(f"wrong at >= {SUGGEST_AT}:", diagnostic, flush=True)

    # deterministic fill: same name + address appears elsewhere in the file WITH exactly one NPI
    det_records = con.execute("""SELECT coalesce(sum(len(missing_record_ids)), 0) FROM all_recipients
        WHERE known_npi IS NOT NULL AND npi_variants = 1 AND len(missing_record_ids) > 0""").fetchone()[0]
    print(f"deterministic fill (same name+address has one NPI elsewhere): {det_records:,} records", flush=True)

    con.execute(f"""
        CREATE TABLE suggestions AS
        SELECT unnest(missing_record_ids) AS record_id, known_npi AS suggested_npi,
               1.0 AS match_probability, NULL::DOUBLE AS match_weight,
               'exact name and address, same file' AS method, 'pending review' AS steward_decision
        FROM all_recipients
        WHERE known_npi IS NOT NULL AND npi_variants = 1 AND len(missing_record_ids) > 0
        UNION ALL
        SELECT unnest(s.record_ids), b.npi, round(b.match_probability, 6), round(b.match_weight, 3),
               'splink, p >= {SUGGEST_AT}', 'pending review'
        FROM left_side s JOIN best b ON b.left_id = s.unique_id
        WHERE s.role = 'missing' AND b.match_probability >= {SUGGEST_AT}""")
    con.execute("DETACH wh")
    con.execute(f"ATTACH '{db}' AS wh")
    con.execute("CREATE SCHEMA IF NOT EXISTS wh.governance")
    con.execute("CREATE OR REPLACE TABLE wh.governance.npi_match_suggestions AS SELECT * FROM suggestions")

    SUMMARY.write_text(json.dumps({
        "method": "Splink 5 (Fellegi-Sunter), DuckDB backend; comparisons: first/last name Jaro-Winkler, "
                  "city, state, ZIP5 exact; trained on the data (u by random sampling, m by EM)",
        "recipients_without_npi": n_missing, "records_without_npi": int(n_records_missing),
        "evaluation_recipients": n_eval, "evaluation": evaluation,
        "first_name_rule": not args.no_first_name_rule, "wrong_at_threshold": diagnostic,
        "suggest_threshold": SUGGEST_AT, "suggested_recipients": found, "suggested_records": int(found_records or 0),
        "deterministic_fill_records": int(det_records),
    }, indent=2, default=str), encoding="utf-8")
    print(f"wrote governance.npi_match_suggestions and {SUMMARY}")


if __name__ == "__main__":
    main()
