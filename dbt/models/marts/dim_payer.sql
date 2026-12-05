-- One row per paying company. A few payer ids appear under 2 names (renames, mergers): the version used
-- on the most records wins, ties broken by the later-sorting name, and the number of variants is kept so
-- the choice is visible (reported_variants = distinct name/state/country combinations for the id).

with names as (
    select payer_id, payer_name, payer_state, payer_country, count(*) as records
    from {{ ref('stg_general_payments') }}
    group by all
),

ranked as (
    select *,
           row_number() over (partition by payer_id order by records desc, payer_name desc) as rn,
           count(*)     over (partition by payer_id)                                       as reported_variants
    from names
)

select
    payer_id,
    payer_name,
    payer_state,
    payer_country,
    reported_variants
from ranked
where rn = 1
