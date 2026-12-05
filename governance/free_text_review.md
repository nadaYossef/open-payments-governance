# Free-text scan: manual review (ISS-011)

Scanner: `privacy/scan_free_text.py` (Presidio + spaCy `en_core_web_sm`, plus an NPI recognizer and a
title + surname recognizer). Counts: `governance/free_text_scan.json`. No names are quoted here; the examples
below describe the pattern, not the text.

## What was scanned

136,240 distinct `Contextual_Information` texts, covering 903,189 payment records. Final run: 819 texts
(3,202 records) contain at least one finding and are redacted in the shared view.

## Review of the first run (Presidio defaults + allow list), reviewer: data steward

| Sample | Size | Result |
|---|---|---|
| Flagged texts, random | 50 | 33 really contain a person's name: **text-level precision about 66%** |
| Same 50: a name still visible after redaction | 33 with a name | 7 still showed a name or number (21%) |
| Unflagged texts, random | 60 | 0 names; almost all are internal expense ids (`;4107093;CONCUR;...`) |
| Unflagged texts containing "with", "Dr" or "Dr." (337 in total) | 50 | about 3 contain a name (all-caps names, initials such as "Anthony C.") |

False positives (the 17 of 50 without a person): month names in all caps, "Lunch Demo", hotel names, event
names, expense ids. Over-redaction hides a harmless word; that is the safe direction for a shared view, so the
threshold was not raised to remove them.

Misses in flagged texts, and the fix:

| Miss | Fix |
|---|---|
| A 10-digit NPI written in the note | `NPI` recognizer: 10 digits starting with 1 or 2 that pass the NPI check digit (invoice numbers fail it) |
| An NPI glued to the next word ("...07on") | digit-only boundaries instead of word boundaries |
| A surname after a title that spaCy did not tag ("Dr. X", "Drs. X and Y") | `TITLED_NAME` recognizer: title + up to 4 capitalised names, case-sensitive (Presidio's default is case-insensitive, which made `[A-Z]` match "staff") |
| Lowercase "dr x" | the title and the first word after it match in any case |

After the fixes: +16 texts with a titled name, +3 with an NPI (819 texts in total).

## Known limits (left open in ISS-011)

- Names without a title, in all caps or as initials are still missed sometimes (about 3 in 50 of the
  high-risk texts above). A larger spaCy model (`en_core_web_lg`) or a transformer NER would catch more.
- The masked view joins redacted text by md5, so a text added after the last scan shows NULL (fails closed),
  never the raw text.
