-- Re-identification risk in the shared view. Even without names, a rare combination of quasi-identifiers
-- (state + ZIP3 + profession + specialty) can point at one person. k-anonymity: every combination should
-- cover at least k (var k_anonymity_k = 5) different recipients. Returned rows are the combinations below k.
-- The view already suppresses ZIP3 for small groups; what remains are combinations that are small even at
-- state level (rare specialties in small states).
-- WARN, not error: the CMS data is public by law and already names everyone, so this measures how much
-- protection the shared view adds, and the count is tracked in the scorecard (ISS-015).
{{ config(severity='error', warn_if='>0', error_if='>1000000') }}

select recipient_state, recipient_zip3, recipient_primary_type, recipient_specialty,
       count(distinct recipient_key) as recipients
from {{ ref('v_payments_masked') }}
where recipient_key is not null
group by all
having count(distinct recipient_key) < {{ var('k_anonymity_k') }}
