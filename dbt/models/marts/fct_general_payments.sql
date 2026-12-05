-- One row per payment record, shareable grain: ids and payment facts, no names or street addresses.
-- The recipient NPI is kept because it is a public registry identifier and the join key to NPPES;
-- it is still classified personal (governance/classification.csv) and masked in the shared view.

select
    record_id,
    payment_date,
    program_year,
    change_type,
    payer_id,
    recipient_type,
    recipient_npi,
    recipient_profile_id,
    teaching_hospital_ccn,
    recipient_state,
    recipient_country,
    recipient_specialty,
    amount_usd,
    payments_in_record,
    payment_form,
    payment_nature,
    nature_group,
    is_product_related,
    product_type,
    product_category,
    physician_has_ownership,
    is_disputed,
    _load_id
from {{ ref('stg_general_payments') }}
