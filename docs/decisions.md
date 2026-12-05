# Decisions

Each entry: the decision, what else was considered, and the evidence that settled it.

## Storage and loading

**DuckDB, one file, 2 GB memory cap.** The payments file is 16 M rows × 91 columns (about 9 GB of CSV).
DuckDB reads it directly, spills to disk under a memory limit, and needs no server. A server database
(Postgres) would add real user accounts. That is the one thing this choice gives up, see *Access tiers*.

**Raw tables keep every column as text.** A cast that fails on load loses the bad value and the
evidence of it. Typing happens in dbt staging, and `assert_typing_lost_nothing` unpivots raw against staging
to prove no non-empty value became NULL.

**Load only 16 of 330 NPPES columns.** Validation needs the NPI, entity type, name, practice state,
enumeration and deactivation dates. Everything else (mailing addresses, phone numbers, other identifiers) is
personal data with no use here: data minimisation.

**Register a source only after its zip CRC passes.** A power cut left a full-size file with zeroed blocks
(ISS-009). Size and SHA-256 would have registered a damaged file; the CRC check refuses it.

## Quality

**Two test tools, one scorecard.** dbt tests guard the model (keys, joins, rules) and stop the build.
Great Expectations measures rates per column. The scorecard maps both, and the accuracy checks, onto
the same dimensions, so a reader sees one table.

**Rules as dbt vars.** CMS total, tolerance, review threshold, accepted change types and k all live in
`dbt_project.yml`. A new program year changes one file.

**Warn with a count, error with a limit.** `config(severity='error', warn_if='>0', error_if='>N')`. Known
source issues (individuals without NPI) warn and are tracked; a broken total or an unclassified shared column
stops the build.

**NULL is unknown, not false.** 2,800 deactivated NPIs have redacted registry rows. Treating "no entity type"
as "not an individual" turned a data-availability gap into a false accuracy failure.

**Exact counts for anything reported.** An approximate distinct count said 373 payment dates in a 365-day
year. Reported numbers come from exact queries.

## Identity

**Splink with a measured threshold.** Name + address matching has no ground truth for the records that need
it, so 5,000 recipients with a known NPI were matched with it hidden. 0.99 gives 99.7% precision at 57% recall.
0.95 drops to 77.5% precision for 1 point of recall, so 0.99 was chosen.

**Make the run deterministic before trusting it.** Two runs of the same code gave 99.8% and 76% precision.
DuckDB does not guarantee row order without `ORDER BY`, so the evaluation sample and the training samples
changed between runs. With ordered ids, an md5-ordered sample and a seeded u-sampling, three runs give
identical results.

**Suggestions, not corrections.** Matches go to `governance.npi_match_suggestions` with an empty
`steward_decision`. The payments table is never updated by a model.

## Privacy

**Salted pseudonyms, salt in a table.** An unsalted hash of a public identifier can be reversed by hashing
every NPI in the registry. The salt is random, stored in `restricted._key_salt`, and joined in the model.
An environment variable templated into SQL would have been written into `target/compiled/` and the logs.

**Pseudonymise the record id too.** A sample of the shared view showed the public CMS `record_id`, which
undoes the NPI pseudonym in one join against the CMS file. It is replaced by a salted `record_key` (same salt,
different prefix). Payer, date and amount stay: they are what the data is for, and the residual linkage risk
is written in the policy.

**Redact free text by entity type, over-redact rather than leak.** Manual review: about 66% of flagged texts
really name a person. Raising the threshold would cut false positives and let real names through, and for a
shared view a hidden harmless word costs less than a leaked name. Two recognizers were added after the review:
NPI (with check digit) and title + surname.

**Fail closed on unscanned text.** The view joins redacted text by md5; a text that was never scanned
shows NULL instead of the raw value.

**Suppress ZIP3 only where the group is small.** Options measured on the view, as the share of
recipient-group memberships in combinations under k = 5:

| Option | Under k |
|---|---|
| ZIP3 + full specialty for everyone | 7.9% |
| Specialty cut to 2 levels | 3.0% |
| Specialty cut to top level (nearly always "Allopathic & Osteopathic Physicians") | 0.7%, but the specialty is lost |
| **ZIP3 suppressed in small groups only** | about 1.3%, full detail elsewhere |

**Access tiers as schemas.** DuckDB has no roles. The tiers (`raw`, `staging`, `marts`, `restricted`,
`governance`, `shared`) are schemas, and the grants they would map to are written in the policy.

## Lineage

**OpenLineage to a file instead of Marquez.** Marquez runs on Docker (Postgres + API), and Docker is off
on this machine. The events are the same: `lineage/emit_lineage.py` writes standard RunEvents from the dbt
manifest and the declared inputs and outputs of each script. Changing the transport to HTTP sends the same
history to Marquez or DataHub.
