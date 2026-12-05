-- One row per recipient NPI seen in the payments: is the NPI itself valid, and does the registry agree
-- with what the paying companies reported? Accuracy can't be checked inside one file; it needs an
-- independent source, and NPPES is the official one.
-- Person-level values (names) are compared here but only the yes/no result leaves the model.

with by_npi as (
    select
        recipient_npi                                   as npi,
        mode(recipient_type)                            as recipient_type,
        mode(recipient_state)                           as reported_state,
        mode(upper(trim(recipient_last_name)))          as reported_last_name,
        count(*)                                        as records,
        sum(amount_usd)                                 as amount_usd,
        min(payment_date)                               as first_payment,
        max(payment_date)                               as last_payment
    from {{ ref('stg_general_payments') }}
    where recipient_npi is not null
    group by recipient_npi
)

select
    p.npi,
    p.recipient_type,
    p.records,
    p.amount_usd,
    p.first_payment,
    p.last_payment,
    {{ npi_check_digit_ok('p.npi') }}                                   as check_digit_ok,
    n.npi is not null                                                   as in_registry,
    -- CMS publishes only number + deactivation date for most deactivated NPIs: then the checks below
    -- are UNKNOWN (NULL), not failed. Counting unknown as failed made 2,796 redacted rows look like errors.
    n.npi is not null and n.entity_type is not null                     as registry_details_published,
    n.entity_type                                                       as registry_entity_type,
    n.entity_type = 'individual'                                        as registered_as_individual,
    n.enumeration_date <= p.first_payment                               as issued_before_first_payment,
    -- deactivated on or before the last payment and not reactivated in between
    not coalesce(n.deactivation_date <= p.last_payment
                 and not coalesce(n.reactivation_date > n.deactivation_date
                                  and n.reactivation_date <= p.last_payment, false), false)
                                                                        as active_at_last_payment,
    p.reported_state = n.practice_state                                 as state_agrees,
    p.reported_last_name = upper(trim(n.last_name))                     as last_name_agrees
from by_npi p
left join {{ ref('stg_nppes_providers') }} n on n.npi = p.npi
