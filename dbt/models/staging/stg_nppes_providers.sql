-- One row per NPI, typed. For most deactivated NPIs CMS publishes only the number and the deactivation
-- date (360,013 of 379,389 have no entity type), so names are NULL for them: an NPI that exists here is
-- not necessarily an active provider.

with src as (
    select * from {{ source('raw', 'nppes_providers') }}
)

select
    "NPI"                                                                    as npi,
    case "Entity Type Code" when '1' then 'individual' when '2' then 'organisation' end as entity_type,
    nullif("Provider Last Name (Legal Name)", '')                            as last_name,
    nullif("Provider First Name", '')                                        as first_name,
    nullif("Provider Middle Name", '')                                       as middle_name,
    nullif("Provider Name Suffix Text", '')                                  as name_suffix,
    nullif("Provider Credential Text", '')                                   as credential,
    nullif("Provider Business Practice Location Address City Name", '')      as practice_city,
    nullif("Provider Business Practice Location Address State Name", '')     as practice_state,
    left(nullif("Provider Business Practice Location Address Postal Code", ''), 5) as practice_zip5,
    nullif("Healthcare Provider Taxonomy Code_1", '')                        as taxonomy_code_1,
    "Healthcare Provider Primary Taxonomy Switch_1" = 'Y'                    as taxonomy_1_is_primary,
    try_strptime("Provider Enumeration Date", '%m/%d/%Y')::date              as enumeration_date,
    try_strptime("NPI Deactivation Date", '%m/%d/%Y')::date                  as deactivation_date,
    try_strptime("NPI Reactivation Date", '%m/%d/%Y')::date                  as reactivation_date,
    try_strptime("Last Update Date", '%m/%d/%Y')::date                       as last_update_date,
    -- active = never deactivated, or reactivated after the last deactivation
    coalesce(try_strptime("NPI Reactivation Date", '%m/%d/%Y') > try_strptime("NPI Deactivation Date", '%m/%d/%Y'),
             nullif("NPI Deactivation Date", '') is null)                    as is_active,
    _load_id
from src
