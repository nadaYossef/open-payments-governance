"""Find and redact personal data in the free-text column Contextual_Information (ISS-011), with Presidio.

Usage:  python privacy/scan_free_text.py [--db ../data/warehouse/open_payments.duckdb]

- Each DISTINCT text is scanned once (the column repeats a lot: "Informational Meal" x 487,132).
- Entities: PERSON (spaCy en_core_web_sm), EMAIL_ADDRESS, PHONE_NUMBER, US_SSN, plus two recognizers added
  after reviewing a sample of the first run:
    NPI          a 10-digit number that passes the NPI check digit (the first run left "(1952748022)" in a note; digits-only boundaries catch "...6507on")
    TITLED_NAME  "Dr. Smith", "dr ferrera", "Drs. Smith and Jones": the small spaCy model misses many surnames after
                 a title. The title and the first word match in any case; further names must be capitalised.
- Allow list: paying-company and product names are not people. Without it "products manufactured by
  <Company>" flags the company as a PERSON.
- Writes governance.free_text_findings (one row per text with a finding: md5, entity types, counts; no text)
  and governance.free_text_redacted (md5 -> text after redaction, for every distinct text), used by the masked
  view; and a summary JSON. A detected entity is replaced by its type, e.g. <PERSON>.
- Fails closed: the masked view joins on md5, so a text added after the last scan shows as NULL, not raw.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import duckdb
import pandas as pd
from presidio_analyzer import AnalyzerEngine, BatchAnalyzerEngine, Pattern, PatternRecognizer
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "quality"))
from npi import is_valid_npi  # noqa: E402
SUMMARY = REPO / "governance" / "free_text_scan.json"
ENTITIES = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "NPI", "TITLED_NAME"]


class NpiRecognizer(PatternRecognizer):
    """10 digits starting with 1 or 2; kept only if the check digit is right (cuts invoice and cheque numbers)."""
    def __init__(self):
        super().__init__(supported_entity="NPI", patterns=[Pattern("npi", r"(?<!\d)[12]\d{9}(?!\d)", 0.5)])

    def validate_result(self, pattern_text: str) -> bool:
        return is_valid_npi(pattern_text)


TITLED_NAME = PatternRecognizer(supported_entity="TITLED_NAME", patterns=[Pattern(
    "title + surname(s)",
    r"\b(?i:dr|drs|doctor)\.?\s+[A-Za-z][A-Za-z'\-]+(?:(?:\s*,\s*|\s+and\s+|\s+&\s+|\s+)[A-Z][A-Za-z'\-]+){0,3}",
    0.7)],
    global_regex_flags=re.DOTALL | re.MULTILINE)   # case-SENSITIVE: Presidio's default ignores case, so [A-Z] would match 'staff'
MIN_SCORE = 0.6


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(REPO.parent / "data" / "warehouse" / "open_payments.duckdb"))
    args = ap.parse_args()

    con = duckdb.connect(args.db, read_only=True)
    con.execute("SET memory_limit='2GB'")
    texts = con.execute("""SELECT contextual_information, count(*) FROM staging.stg_general_payments
                           WHERE contextual_information IS NOT NULL GROUP BY 1""").fetchall()
    allow = {r[0] for r in con.execute("""
        SELECT DISTINCT payer_name FROM staging.stg_general_payments UNION
        SELECT DISTINCT submitter_name FROM staging.stg_general_payments UNION
        SELECT DISTINCT product_name FROM staging.stg_general_payments WHERE product_name IS NOT NULL""").fetchall()}
    con.close()
    print(f"{len(texts):,} distinct texts covering {sum(n for _, n in texts):,} records; allow list {len(allow):,} names",
          flush=True)

    nlp = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}]}).create_engine()
    analyzer = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
    analyzer.registry.add_recognizer(NpiRecognizer())
    analyzer.registry.add_recognizer(TITLED_NAME)
    batch = BatchAnalyzerEngine(analyzer_engine=analyzer)
    anonymizer = AnonymizerEngine()

    values = [t for t, _ in texts]
    results = batch.analyze_iterator(values, language="en", entities=ENTITIES, score_threshold=MIN_SCORE,
                                     allow_list=sorted(allow), batch_size=256, n_process=1)
    findings, redacted, by_entity, records_by_entity = [], [], Counter(), Counter()
    for i, ((text, records), hits) in enumerate(zip(texts, results), start=1):
        md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
        if hits:
            types = sorted({h.entity_type for h in hits})
            findings.append((md5, ",".join(types), len(hits), records))
            for t in types:
                by_entity[t] += 1
                records_by_entity[t] += records
            out = anonymizer.anonymize(text=text, analyzer_results=hits,
                                       operators={"DEFAULT": OperatorConfig("replace")})  # -> <ENTITY_TYPE>
            redacted.append((md5, out.text))
        else:
            redacted.append((md5, text))
        if i % 20000 == 0:
            print(f"  scanned {i:,} / {len(texts):,}", flush=True)

    con = duckdb.connect(args.db)
    con.execute("CREATE SCHEMA IF NOT EXISTS governance")
    f_df = pd.DataFrame(findings, columns=["text_md5", "entity_types", "entities", "records"])
    r_df = pd.DataFrame(redacted, columns=["text_md5", "redacted_text"])
    con.execute("CREATE OR REPLACE TABLE governance.free_text_findings AS SELECT * FROM f_df")
    con.execute("CREATE OR REPLACE TABLE governance.free_text_redacted AS SELECT * FROM r_df")
    con.close()

    summary = {"run_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "detector": "Presidio + spaCy en_core_web_sm", "min_score": MIN_SCORE, "entities": ENTITIES,
               "distinct_texts": len(texts), "records_with_text": sum(n for _, n in texts),
               "texts_with_findings": len(findings), "records_with_findings": sum(f[3] for f in findings),
               "texts_by_entity": dict(by_entity), "records_by_entity": dict(records_by_entity)}
    SUMMARY.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
