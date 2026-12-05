-- A reported payment or transfer of value is always worth something: zero or negative is an error.
select record_id, amount_usd
from {{ ref('stg_general_payments') }}
where amount_usd <= 0
