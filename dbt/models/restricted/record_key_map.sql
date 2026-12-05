-- RESTRICTED. CMS record_id -> record_key used in the shared view.
-- record_id is public: anyone with the CMS file could join a masked row back to the named original by it.
-- Same salt as recipient_key_map (restricted._key_salt), with a different prefix so the two keys never collide.

select
    p.record_id,
    'P' || left(sha256('record:' || p.record_id::varchar || s.salt), 16)   as record_key
from {{ ref('stg_general_payments') }} p
cross join {{ source('restricted', '_key_salt') }} s
