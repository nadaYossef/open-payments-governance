-- NPIs are exactly 10 digits. (The check digit is validated in stage 3: governance/npi.py + rpt_npi_validation.)
select record_id, recipient_npi
from {{ ref('stg_general_payments') }}
where recipient_npi is not null
  and not regexp_full_match(recipient_npi, '[0-9]{10}')
