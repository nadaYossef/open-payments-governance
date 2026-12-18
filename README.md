# Open Payments data governance

**Question:** can 16 million public records of industry payments to US doctors be turned into a dataset
that is *trustworthy* (each number checked against its source and the national provider registry) and
*safe to share* (no one identifiable), and can every step be shown?

CMS Open Payments publishes every payment drug and device makers make to physicians, other practitioners
and teaching hospitals. The PY2025 file has 16.1 M rows and 91 columns, and it names about a million
providers. This project builds a governed warehouse on it: sources registered by checksum, data tested
in three layers, provider IDs validated against the NPPES registry, missing IDs matched by record
linkage, free text scanned for personal data, and a masked view that is the only thing meant for sharing.
Every decision is in a file, and a test enforces it.

**Results in one paragraph:** the load reconciles to CMS's published total ($3,923,550,962.80 vs
$3.92 B). All 26 column expectations and 66 of 68 dbt nodes and tests pass, with 2 tracked warnings.
Every NPI has a valid check digit, but 3,211 were issued *after* their first payment, and $4.03 M went to NPIs
on or after deactivation. Record linkage suggests NPIs for 1,109 of 7,254 payments that lack one,
at 99.7% precision measured on a hidden-answer sample. 819 free-text notes naming people are redacted.
ZIP codes are suppressed where fewer than 5 people share a profile. [Results](#results) has the details.

## Architecture

```
download.cms.gov (Open Payments PY2025, NPPES Nov 2026)
      │ ingest/download_sources.py   resumable download, zip CRC check, SHA-256 → governance/source_register.csv
      ▼
DuckDB  raw.*            every column as text, as delivered, with load id     ingest/load_raw.py
      │ dbt
      ▼
staging.*  typed, labelled ──► marts.*  dim_payer, fct_general_payments, reports, rpt_npi_validation
      │                                    │
      ├─ quality/run_expectations.py (GX)  ├─ quality/accuracy_checks.py (NPPES)
      ├─ matching/match_missing_npi.py (Splink)  → governance.npi_match_suggestions (steward review)
      ├─ privacy/scan_free_text.py (Presidio)    → governance.free_text_redacted
      ▼
restricted.recipient_key_map (salted pseudonyms)   ──►   shared.v_payments_masked   (the only shared object)
      │
quality/scorecard.py → docs/quality_scorecard.md      lineage/emit_lineage.py → OpenLineage events + docs/lineage.md
```

| Concern | Tool | Why this tool |
|---|---|---|
| Storage | **DuckDB** | 16 M rows × 91 columns on a laptop with a 2 GB memory cap; one file, SQL, no server |
| Transform and rules | **dbt 1.12** (dbt-duckdb) | models plus data tests, unit tests and singular tests; business rules as vars in one file |
| Column quality | **Great Expectations 1.25** | measured rates per column (`mostly`), closer to how an owner states quality |
| Identity | **Splink 5** | probabilistic record linkage (Fellegi–Sunter) with weights learned from the data |
| Personal data in text | **Presidio** + spaCy | named-entity detection plus custom recognizers, redaction by entity type |
| Lineage | **OpenLineage** (file transport) | standard events; the same file can be replayed into Marquez or DataHub |
| Code tests | **pytest** | check digit, recognizers, ingest helpers |

## Governance

| Area | Where | Enforced by |
|---|---|---|
| Policy: roles, tiers, retention | [docs/governance_policy.md](docs/governance_policy.md) | the items below |
| Source register (URL, licence, SHA-256) | [governance/source_register.csv](governance/source_register.csv) | download script registers only after a CRC check |
| Data dictionary vs file | [governance/data_dictionary_general_payments.csv](governance/data_dictionary_general_payments.csv), [dictionary_vs_file.csv](governance/dictionary_vs_file.csv) | profile run |
| Column classification | [governance/policy/classification.csv](governance/policy/classification.csv) (also a dbt seed) | `assert_shared_columns_classified` |
| Business rules | `dbt/dbt_project.yml` vars | singular tests read the vars |
| Issue log | [governance/issue_log.csv](governance/issue_log.csv) (15 issues) | closed only with evidence |
| Quality scorecard | [docs/quality_scorecard.md](docs/quality_scorecard.md) | regenerated from tool outputs |
| Lineage | [docs/lineage.md](docs/lineage.md), `governance/lineage/openlineage_events.jsonl` | generated from the dbt manifest |
| Free-text review | [governance/free_text_review.md](governance/free_text_review.md) | manual sample review |

## Results

### Reconciliation and quality

| Check | Result |
|---|---|
| Rows loaded | 16,131,856 payments, 0 rejected lines; NPPES 9,891,116 providers (16 of 330 columns kept) |
| Total vs CMS | $3,923,550,962.80 vs $3.92 B published (within 0.25%) |
| Great Expectations | 26 / 26 expectations met (e.g. NPI missing on 0.27% of rows, NPPES entity type missing 3.6%) |
| dbt | 66 pass, 2 warn, 0 error (11 models, 2 seeds, 52 data tests, 3 unit tests) |
| Scorecard | 94 checks: 89 pass, 2 warn (tracked issues), 3 fail (NPI timing, ISS-013 and ISS-014) |

### NPI accuracy against NPPES (1,020,608 distinct NPIs)

| Check | Failing | |
|---|---|---|
| Check digit (Luhn, prefix 80840) | 0 | |
| In the registry | 4 | |
| Issued before the first payment | 3,211 NPIs (0.32%) | 6,966 of their records are dated before the NPI existed, median 86 days (ISS-013) |
| Active at the last payment | 1,203 NPIs (0.12%) | The issue log (ISS-014) counts 2,768 records, $4.03 M, dated on or after deactivation, across 1,227 NPIs. The two figures come from different checks (NPI level here, record level in the log) and the 24-NPI difference is not yet reconciled |
| Registry details published | 2,800 NPIs redacted by NPPES | counted as *unknown*, not as failed |

### Missing NPIs: record linkage

7,254 payments to individuals have no NPI (ISS-012). Splink compared 2,104 distinct name + address
profiles with the registry (7.5 M candidate pairs after blocking). To measure quality, 5,000 recipients whose
NPI *is* known were matched with it hidden:

| Threshold | Precision | Recall |
|---|---|---|
| 0.50 | 79.5% | 65.7% |
| 0.95 | 77.5% | 58.0% |
| **0.99 (used)** | **99.7%** | 57.0% |

At 0.99: 533 records get a suggestion, and 576 more are filled by an exact rule (the same name and address appear
elsewhere with exactly one NPI). Suggestions wait for a steward's decision. Nothing is written back
automatically. Three runs give identical numbers; making the run deterministic was a fix in itself
([decisions](docs/decisions.md)).

### Privacy

| Control | Result |
|---|---|
| Direct identifiers | names, street address, city and profile id dropped from the shared view |
| Public keys | CMS `record_id` replaced by a salted `record_key`; it would otherwise join a row back to the named CMS row |
| Pseudonym | NPI → `R` + 16 hex of sha256(NPI + secret salt); the salt is a restricted table, never in code or logs |
| Free text | 819 of 136,240 distinct notes (3,202 records) redacted: person names, NPIs, emails, phones; ~66% precision on manual review, over-redaction accepted |
| Re-identification | ZIP3 suppressed where state + ZIP3 + profession + specialty covers < 5 recipients; small groups fell from 71,298 to 10,864 (rare specialties, tracked as ISS-015) |

## Run it

Python 3.12. The data is not in the repo: about 1.2 GB + 1.1 GB of zips, downloaded and verified by the script.

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements.txt

python ingest\download_sources.py          # resumable; verifies CRC and SHA-256
python ingest\load_raw.py                  # raw.* in ..\data\warehouse\open_payments.duckdb (2 GB memory cap)
python ingest\profile_raw.py
python privacy\init_key_salt.py            # once: creates the pseudonym salt

cd dbt; dbt build --profiles-dir .; cd ..  # first build: staging + marts
python matching\match_missing_npi.py
python privacy\scan_free_text.py
cd dbt; dbt build --profiles-dir .; dbt docs generate --profiles-dir . --target-path target/docs; cd ..
#   (shared view needs the two tables above; docs go to their own folder so they do not overwrite the test results)

python quality\run_expectations.py
python quality\accuracy_checks.py
python quality\scorecard.py
python lineage\emit_lineage.py
pytest -q
```

`sample_data/` has small extracts of the outputs (reports, the masked view, the scorecard) so the results can be
read without running anything.

## Limits

- One program year (PY2025, initial publication). CMS republishes with corrections each year; disputes are not loaded.
- DuckDB has no user accounts, so access tiers are schemas and the grants are documented, not enforced.
- The source is public: someone holding the CMS file can match a masked row by payer + date + amount. The shared
  view prevents casual identification, not a determined linkage attack (see the policy, section 6).
- Presidio with the small spaCy model misses some names without a title; see the review for measured rates.
- Record linkage on name and address cannot separate family members at the same practice (the 9 wrong
  pairs at 0.99 share first name and address).

## Data

CMS Open Payments PY2025 general payments and the NPPES NPI registry are US federal government data in the public
domain. Sources, URLs and checksums: [governance/source_register.csv](governance/source_register.csv).
