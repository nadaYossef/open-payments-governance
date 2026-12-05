# Data governance policy: Open Payments PY2025 warehouse

This policy covers the warehouse built in this repository from two public sources: CMS Open Payments
PY2025 general payments and the NPPES NPI registry. The data is public by law, but it names about a million
health-care providers, so it is handled as personal data. Each rule below names the file or test that
enforces it. A rule with nothing enforcing it is a wish, not a policy.

## 1. Roles

| Role | Who (in a real team) | Responsible for |
|---|---|---|
| Data owner | Compliance lead | Decides who may see each tier; signs off the classification policy |
| Data steward | Analyst assigned to the dataset | Keeps the issue log, reviews flagged payments and NPI suggestions, answers "what does this column mean" |
| Data custodian | Data engineer | Runs ingest and dbt, keeps the salt and the warehouse file safe, applies access tiers |
| Consumer | Anyone outside the data team | Uses `shared.*` only |

In this portfolio project one person holds every role. The split still matters: each decision in the repo is
recorded where the role that owns it would look for it.

## 2. Sources and intake

- Every file is listed in `governance/source_register.csv` with its URL, publisher, licence, size and SHA-256.
- A file is registered only after its zip CRC check passes (`ingest/download_sources.py`). A file damaged on
  disk is fixed and re-verified, never loaded (ISS-009).
- Raw tables keep every column as text, exactly as delivered, with `_source_file` and `_load_id` on each row.
  `raw._load_log` ties each load to the registered SHA-256.
- **Data minimisation:** NPPES has 330 columns. Only the 16 needed for validation are loaded, and the
  reason for each is in `ingest/load_raw.py` (`NPPES_KEEP`).

## 3. Classification

Every column of the payments file has one class in `governance/policy/classification.csv`. The same file is a
dbt seed, so the policy that people read is also the one the tests read.

| Class | Meaning | Examples | Shared view rule |
|---|---|---|---|
| public | Facts about companies, products, amounts, dates | payer name, amount, nature of payment | keep |
| internal | Technical or program fields with no meaning outside the team | record id, change type, program year | keep or drop as needed |
| personal: direct identifier | Names or numbers that identify a person on their own | first/last name, street address, NPI, profile id | drop, or replace with a pseudonym |
| personal: quasi-identifier | Harmless alone, identifying in combination | ZIP, city, state, specialty, profession | generalise (ZIP to 3 digits, city dropped) |
| pseudonymous | A key that stands for a person but cannot be reversed outside the warehouse | `recipient_key` | keep |
| free text: may contain personal data | Text written by the submitter | `Contextual_Information` | keep only after redaction |

Enforced by `dbt/tests/assert_shared_columns_classified.sql`: a column added to the shared view without a
class, or with a class that may not be shared, fails the build.

## 4. Access tiers

| Schema | Contents | Who |
|---|---|---|
| `raw` | Files as delivered | Custodian |
| `staging`, `marts` | Typed, tested, modelled data, still with names | Data team |
| `restricted` | NPI to pseudonym map, the secret salt | Custodian only |
| `governance` | Scan findings, match suggestions, redacted text | Data team; steward reviews |
| `reference` | Seeds: classification, reviewed large payments | Data team |
| `shared` | `v_payments_masked`, the only object for consumers | Everyone with a business need |

DuckDB is a single file and has no user accounts, so in this project the tiers are schemas, and grants are
written down rather than enforced. On a server database (Postgres, BigQuery, Snowflake) each schema maps to
a role, and consumers get `SELECT` on `shared` only.

## 5. Pseudonyms

- The shared view replaces the CMS `record_id` with a salted `record_key`. The record id is public, so it
  would join a masked row straight back to the named row in the CMS file.
- The shared view replaces the NPI with `recipient_key = 'R' + first 16 hex of sha256(NPI + salt)`.
- NPIs are public, so an unsalted hash could be reversed by hashing all 9.9 M registry NPIs. The salt is
  random, created once by `privacy/init_key_salt.py`, and stored in `restricted._key_salt`. It is joined in the
  model, never templated into SQL, so it never appears in code, compiled SQL or logs.
- The same salt gives the same keys on every rebuild. Deleting the salt rotates all keys; do that only if the
  keys may have leaked.

## 6. Re-identification risk

Removing names is not enough: a rare combination of state + ZIP3 + profession + specialty can point at one
person. `assert_shared_view_k_anonymity` counts combinations covering fewer than k = 5 recipients and warns
with the number (ISS-015). The data is already public with names, so the warning measures the protection the
view adds rather than blocking the build. ZIP3 is already suppressed for groups below k; the warnings left are
rare specialties that are small even at state level.

**Limit:** the source is public. Anyone holding the CMS file can still match a masked row by payer + date +
amount, which are kept because they are the point of the data. The shared view protects against casual
identification and accidental spread of names; it is not anonymisation against someone who holds the
original file. A share with outside parties that need stronger guarantees would round amounts, shift dates
to the month, or publish aggregates only.

## 7. Free text

`Contextual_Information` is scanned with Presidio (`privacy/scan_free_text.py`). Detected people, e-mail
addresses, phone numbers and similar are replaced by `<ENTITY_TYPE>` tags, and only the redacted text reaches
the shared view. Company and product names are on an allow list, because otherwise the person detector tags
them. The findings table keeps counts and entity types, never the original text (ISS-011).

## 8. Data quality

- Rules live in one place: `dbt/dbt_project.yml` vars (program year, CMS total and tolerance, review threshold,
  accepted change types).
- Checks run in three layers: dbt tests (structure and business rules), Great Expectations (column
  expectations with measured rates), and accuracy checks against NPPES (`quality/accuracy_checks.py`).
- `quality/scorecard.py` merges all three into `governance/quality_scorecard.csv` and
  `docs/quality_scorecard.md`, one row per check with its dimension (completeness, validity, accuracy,
  consistency, uniqueness, timeliness, privacy).
- Severity: **error** stops the build (a wrong total, a duplicate key, an unclassified shared column);
  **warn** records a known issue with its count (individuals without NPI, small k-anonymity groups).

## 9. Issues

Every problem found is a row in `governance/issue_log.csv`: date found, source, area, what is wrong, impact,
status and action. An issue is closed only when a test or a reconciliation shows it is fixed, and the closing
evidence is written in the action column. Issues in the source itself (ISS-013, ISS-014) stay open and flagged.
They are not "fixed" by deleting rows, because the CMS totals must still reconcile.

## 10. Changes that need a person

- A payment above `large_payment_review_usd` ($10 M) must be in `dbt/seeds/reviewed_large_payments.csv`,
  otherwise `assert_large_payments_reviewed` fails.
- A `Change_Type` value not in `reviewed_change_types` fails staging until someone looks at it.
- NPI suggestions from matching are written with `steward_decision = NULL`. Nothing is written back to the
  payments until a steward accepts a suggestion.

## 11. Retention

| Data | Keep | Why |
|---|---|---|
| Downloaded source files | Until the next program-year refresh is loaded and reconciled | Allows a reload from the registered SHA-256 |
| `raw`, `staging`, `marts` | Current program year plus the previous one | CMS republishes and corrects prior years each June |
| `restricted._key_salt` | As long as keys are used | Losing it changes every key |
| Governance outputs (issue log, scorecard, evaluations) | Kept in git with the code | They are the audit trail |
| `governance.free_text_findings` | Same as the payments it describes | Counts and entity types only, no text |
