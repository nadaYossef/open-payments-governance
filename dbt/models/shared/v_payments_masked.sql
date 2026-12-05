-- SHARED. The one object meant for people outside the data team: every payment, nothing that names a
-- person. Each column follows its rule in governance/policy/classification.csv (test: assert_shared_columns_classified).
--   names, street address, city, profile id  -> dropped
--   record_id (public CMS key)                -> record_key (salted, restricted.record_key_map)
--   NPI                                       -> recipient_key (salted pseudonym, restricted.recipient_key_map)
--   ZIP5                                      -> ZIP3, and NULL where state + ZIP3 + profession + specialty
--                                                covers fewer than k recipients (marts.k_anonymity_groups, ISS-015)
--   free-text note                            -> Presidio-redacted copy (governance.free_text_redacted)

select
    rk.record_key,
    p.payment_date,
    p.program_year,
    p.change_type,
    p.payer_id,
    d.payer_name,
    p.recipient_type,
    k.recipient_key,
    case when p.recipient_type = 'teaching_hospital' then p.teaching_hospital_ccn end  as teaching_hospital_ccn,
    case when p.recipient_type = 'teaching_hospital' then p.teaching_hospital_name end as teaching_hospital_name,
    p.recipient_state,
    case when p.recipient_type = 'teaching_hospital' or g.recipients >= {{ var('k_anonymity_k') }}
         then left(p.recipient_zip5, 3) end                       as recipient_zip3,
    p.recipient_country,
    p.recipient_primary_type,
    p.recipient_specialty,
    p.amount_usd,
    p.payments_in_record,
    p.payment_form,
    p.payment_nature,
    p.nature_group,
    p.is_product_related,
    p.product_type,
    p.product_category,
    p.product_name,
    p.is_disputed,
    r.redacted_text                                               as contextual_information_redacted,
    p._load_id
from {{ ref('stg_general_payments') }} p
join {{ ref('record_key_map') }} rk on rk.record_id = p.record_id
join {{ ref('dim_payer') }} d on d.payer_id = p.payer_id
left join {{ ref('recipient_key_map') }} k on k.npi = p.recipient_npi
left join {{ source('governance', 'free_text_redacted') }} r on r.text_md5 = md5(p.contextual_information)
left join {{ ref('k_anonymity_groups') }} g
       on  g.recipient_state        is not distinct from p.recipient_state
       and g.recipient_zip3         is not distinct from left(p.recipient_zip5, 3)
       and g.recipient_primary_type is not distinct from p.recipient_primary_type
       and g.recipient_specialty    is not distinct from p.recipient_specialty
