-- ISS-012: a payment to a physician or practitioner should carry their NPI, or it cannot be checked
-- against the registry. 7,254 PY2025 records have none. They are valid CMS records, so this WARNS
-- (and is tracked); it fails only if the problem grows well past what was measured.
{{ config(severity='error', warn_if='>0', error_if='>10000') }}

select record_id, recipient_type, recipient_state
from {{ ref('stg_general_payments') }}
where recipient_type in ('physician', 'non_physician_practitioner')
  and recipient_npi is null
