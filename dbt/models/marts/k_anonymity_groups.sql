-- How many distinct individual recipients share each combination of quasi-identifiers (ISS-015).
-- Aggregate only (no ids), so it sits in marts. The shared view shows ZIP3 only for combinations with at
-- least var('k_anonymity_k') recipients; for smaller ones ZIP3 is suppressed and state is the finest location.

select
    recipient_state,
    left(recipient_zip5, 3)        as recipient_zip3,
    recipient_primary_type,
    recipient_specialty,
    count(distinct recipient_npi)  as recipients
from {{ ref('stg_general_payments') }}
where recipient_type <> 'teaching_hospital' and recipient_npi is not null
group by all
