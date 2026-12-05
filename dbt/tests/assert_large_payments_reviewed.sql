-- ISS-010: very large records dominate every total. Each one above large_payment_review_usd must be in
-- seeds/reviewed_large_payments.csv (who looked, when, what they found) before the data is published.
-- A new one fails the build on purpose: a person reviews it and adds a row to the seed.
select s.record_id, s.amount_usd, s.payment_nature, s.payer_name
from {{ ref('stg_general_payments') }} s
left join {{ ref('reviewed_large_payments') }} r on r.record_id = s.record_id
where s.amount_usd > {{ var('large_payment_review_usd') }}
  and r.record_id is null
