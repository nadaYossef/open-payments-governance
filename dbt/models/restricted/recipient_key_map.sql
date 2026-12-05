-- RESTRICTED. NPI -> recipient_key, the pseudonym used in the shared view.
-- Why a salt: NPIs are public, so any formula of the NPI alone (even a hash) can be reversed by hashing
-- all 9.9 M registry NPIs and looking the result up. With a secret salt the key cannot be recomputed
-- outside this warehouse.
-- The salt is a row in restricted._key_salt (privacy/init_key_salt.py), joined here rather than
-- templated in, so it never appears in code, compiled SQL or logs. Same salt -> same keys on rebuild.

select
    p.recipient_npi                                                as npi,
    'R' || left(sha256(p.recipient_npi || s.salt), 16)             as recipient_key
from (select distinct recipient_npi from {{ ref('stg_general_payments') }} where recipient_npi is not null) p
cross join {{ source('restricted', '_key_salt') }} s
